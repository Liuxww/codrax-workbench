"""Immutable-generation reuse and ordered exact evidence lookup contracts."""
from copy import deepcopy
import pickle
import random

import pytest

from perfsage.fact_query_index import FactQueryIndex
from perfsage import trace_pipeline_vnext as pipeline


def test_points_and_spans_keep_original_order_duplicates_and_boundary_semantics():
    rng = random.Random(812)
    rows = [dict(timestamp_ns=rng.randrange(100), start_ns=rng.randrange(50),
                 end_ns=rng.randrange(50, 100), sender_tid=rng.choice([10, 20]),
                 receiver_tid=rng.choice([10, 20])) for _ in range(100)]
    rows.extend([rows[0], dict(timestamp_ns=20, start_ns=10, end_ns=20,
                              sender_tid=10, receiver_tid=10)])
    index = FactQueryIndex()
    owners = lambda row: (row['sender_tid'], row['receiver_tid'])
    for tid in (10, 20, 30):
        for a, b in [(0, 100), (20, 21), (50, 70), (99, 100)]:
            expected = [row for row in rows if tid in owners(row) and a <= row['timestamp_ns'] < b]
            assert index.point_rows('events', rows, tid, a, b, threads=owners,
                                    timestamp=lambda row: row['timestamp_ns']) == expected
            for inclusive in (False, True):
                expected = [row for row in rows if tid in owners(row) and row['start_ns'] < b
                            and (row['end_ns'] >= a if inclusive else row['end_ns'] > a)]
                actual = index.span_rows('spans', rows, tid, a, b, threads=owners,
                    bounds=lambda row: (row['start_ns'], row['end_ns']), include_end=inclusive)
                assert actual == expected
                assert all(left is right for left, right in zip(actual, expected))


def test_runtime_indexes_are_not_serialized_with_facts():
    index = FactQueryIndex()
    local_factory = lambda rows, states: object()
    rows = [(0, 10, 'running')]
    original = index.state_operator('10', rows, ('running',), local_factory)
    restored = pickle.loads(pickle.dumps(index))
    assert restored.state_operator('10', rows, ('running',), local_factory) is not original


def test_operator_replacement_and_source_list_replacement_invalidate_reuse():
    index = FactQueryIndex()
    factory = lambda rows, states: object()
    rows = [(0, 10, 'running')]
    original = index.state_operator('10', rows, ('running',), factory)
    assert index.state_operator('10', rows, ('running',), factory) is original
    replaced = index.state_operator('10', list(rows), ('running',), factory)
    assert replaced is not original
    assert index.state_operator('10', rows, ('running',), lambda *args: object()) is not replaced


@pytest.mark.parametrize('backend', ['python', 'numpy'])
def test_duplicate_interval_measurement_is_shared_without_reordering(backend):
    delegate = pipeline.StateDurationOperator([(0, 20, 'running')], pipeline.STATES)
    batches = []
    class Operator:
        def query(self, windows, selected_backend):
            batches.append(list(windows))
            return delegate.query(windows, selected_backend)
    windows = [(5, 10), (0, 20), (5, 10), (0, 20)]
    result = pipeline._query_interval_batch(Operator(), windows, backend)
    expected = delegate.query(windows, backend)
    assert batches == [[(5, 10), (0, 20)]]
    assert (result.tolist() if backend == 'numpy' else result) == (
        expected.tolist() if backend == 'numpy' else expected)
    result[0][0] = 999
    assert result[2][0] == 5


def test_hydrated_generation_reuses_operators_and_expansion_rebuilds(monkeypatch):
    raw = {'_compact_index_path': 'unused'}
    reads = []
    def reader(source, windows):
        reads.append(deepcopy(windows))
        return dict(states={'10': [(0, 200_000, 'running', 1, 2, 0)]},
                    functions={'10': []}, thread_names={'10': 'main'}, wakes={}, quality={})
    monkeypatch.setattr(pipeline, '_read_compact_query_facts', reader)
    original = pipeline.StateDurationOperator
    created = []
    def factory(rows, states):
        created.append(rows)
        return original(rows, states)
    monkeypatch.setattr(pipeline, 'StateDurationOperator', factory)
    query = dict(thread_id=10, start_time_us=0, end_time_us=100, analysis_depth='shallow')
    first = pipeline.query_snapshot(raw, [query], 'python')
    assert pipeline.query_snapshot(raw, [query], 'python') == first
    assert len(reads) == len(created) == 1
    pipeline.query_snapshot(raw, [dict(query, end_time_us=200)], 'python')
    assert len(reads) == len(created) == 2


def test_caller_owned_mutable_facts_do_not_reuse_stale_operators():
    raw = dict(states={'10': [(0, 10_000, 'running', 1, 2, 0)]},
               functions={'10': []}, thread_names={'10': 'main'}, wakes={}, quality={})
    query = dict(thread_id=10, start_time_us=0, end_time_us=10, analysis_depth='shallow')
    assert pipeline.query_snapshot(raw, [query], 'python')[0]['states_ns']['running'] == 10_000
    raw['states']['10'][0] = (0, 10_000, 'runnable', 1, 2, None)
    assert pipeline.query_snapshot(raw, [query], 'python')[0]['states_ns']['runnable'] == 10_000


def test_hydration_coverage_lookup_keeps_unordered_compatibility_and_exact_union():
    facts = {}
    for coverage in ([[0, 10], [20, 30]], [[20, 30], [0, 10]], [[0, 20], [10, 30]]):
        cached = dict(windows=coverage, facts=facts)
        plan = pipeline._plan_query_hydration([(2, 8), (22, 28)], cached)
        assert plan.reuse and plan.cached_facts is facts and plan.coverage is coverage
    plan = pipeline._plan_query_hydration([(8, 22)], dict(windows=[[0, 10], [20, 30]], facts=facts))
    assert not plan.reuse and plan.coverage == [[0, 30]]


def test_indexed_wakeup_graph_keeps_budget_frontier_and_resume_order():
    raw = dict(states={'10': [(0, 100, 'sleep', 1, 2)],
                       '20': [(0, 80, 'sleep', 3, 4)],
                       '30': [(0, 70, 'running', 5, 6)]},
               thread_names={'10': 'main', '20': 'binder', '30': 'worker'},
               wakes={'10': [dict(wait_start_ns=0, timestamp_ns=90, waker_tid=20,
                                  exited_state='sleep')],
                      '20': [dict(wait_start_ns=0, timestamp_ns=70, waker_tid=30,
                                  exited_state='sleep')]})
    expected = pipeline.wakeup_graph(raw, 10, 0, 100, max_nodes=8)
    indexed = deepcopy(raw)
    indexed['_fact_query_index'] = FactQueryIndex()
    partial = pipeline.wakeup_graph(indexed, 10, 0, 100, max_nodes=1)
    assert partial['frontier'][0]['thread_id'] == 20
    assert pipeline.wakeup_graph(indexed, 10, 0, 100, max_nodes=8, prior=partial) == expected
    assert pipeline.wakeup_graph(indexed, 10, 0, 100, max_nodes=8) == expected


def test_disjoint_blocker_intervals_use_one_batch_and_keep_each_interval(monkeypatch):
    raw = dict(states={'10': [(0, 2_000_000, 'sleep', 1, 2, None),
                              (2_000_000, 3_000_000, 'running', 2, 3, 0),
                              (3_000_000, 5_000_000, 'sleep', 3, 4, None)],
                       '20': [(0, 5_000_000, 'running', 5, 6, 0)]},
               functions={'10': [], '20': [dict(id=1, parent_id=None, name='decodeImage',
                   start_ns=0, end_ns=5_000_000)]}, quality={},
               thread_names={'10': 'main', '20': 'worker'},
               wakes={'10': [dict(wait_start_ns=0, timestamp_ns=2_000_000, waker_tid=20,
                                  exited_state='sleep'),
                              dict(wait_start_ns=3_000_000, timestamp_ns=5_000_000,
                                   waker_tid=20, exited_state='sleep')]})
    batches = []
    original = pipeline.query_snapshot
    def query(facts, requests, backend):
        batches.append([(r['start_time_us'], r['end_time_us']) for r in requests])
        return original(facts, requests, backend)
    monkeypatch.setattr(pipeline, 'query_snapshot', query)
    investigation = pipeline._sleep_investigations(raw, 10, 0, 5_000_000, [], 'python', {}, {})
    assert batches == [[(0, 2000), (3000, 5000)]]
    blocker = investigation['top_blocker']
    assert blocker['contribution_ns'] == 4_000_000
    assert blocker['result']['states_ns']['running'] == 4_000_000
    assert [(r['start_ns'], r['end_ns']) for r in blocker['result']['functions']] == [
        (0, 2_000_000), (3_000_000, 5_000_000)]
