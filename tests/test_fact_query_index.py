"""Immutable-generation reuse and ordered exact evidence lookup contracts."""
from copy import deepcopy
import pickle
import random

import pytest

from perfsage.fact_query_index import FactQueryIndex
from perfsage import trace_pipeline_vnext as pipeline


def test_long_parent_does_not_force_scanning_finished_children():
    class End:
        comparisons = 0
        def __init__(self, value): self.value = value
        def __gt__(self, other):
            return self.value > (other.value if isinstance(other, End) else other)
        def __le__(self, other):
            End.comparisons += 1
            return self.value <= other
    rows = [dict(start=0, end=End(100_000))]
    rows.extend(dict(start=i, end=End(i+1)) for i in range(1, 32768))
    index = FactQueryIndex()
    result = index.span_rows('nested', rows, 1, 32766, 32768,
        threads=lambda row: [1], bounds=lambda row: (row['start'], row['end']))
    assert result == [rows[0], rows[-2], rows[-1]]
    assert End.comparisons < 100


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


def test_priority_snapshot_preserves_last_input_point_even_if_unsorted():
    rows=[(90,1),(20,2),(70,3),(20,4)]
    index=FactQueryIndex()
    for bound in (0,20,50,70,90,100):
        expected=next((row for row in reversed(rows) if row[0]<=bound),None)
        assert index.last_point('priority',rows,bound,timestamp=lambda row:row[0]) is expected


def test_source_frequency_reference_is_prepared_once_and_replaced_rows_invalidate(monkeypatch):
    from perfsage.analysis import frequency_kernel
    frequencies={'0':[(i,i%300,1) for i in range(1000)]};limits={'0':[(0,0,2000,1)]}
    calls=[];original=frequency_kernel.reference_maximum
    def count(*args):calls.append(True);return original(*args)
    monkeypatch.setattr(frequency_kernel,'reference_maximum',count)
    index=FactQueryIndex()
    for _ in range(10):assert index.maximum_frequency(frequencies,limits)==2000
    assert calls==[True]
    limits['0']=[(0,0,100,1)]
    assert index.maximum_frequency(frequencies,limits)==299
    assert calls==[True,True]


@pytest.mark.parametrize('values',[[0,2**70],[True,1],[float('nan'),3],[],list(range(500))])
def test_frequency_reference_preserves_scalar_type_and_ordered_max(values):
    import math
    from perfsage.analysis.frequency_kernel import reference_maximum
    actual=reference_maximum({'0':[(i,value,1) for i,value in enumerate(values)]},{})
    expected=max(values+[0])
    if isinstance(expected,float) and math.isnan(expected):assert math.isnan(actual)
    else:assert actual==expected and type(actual) is type(expected)


def test_tuple_timelines_preserve_unordered_duplicates_and_carried_values():
    rows=[(90,1),(20,2),(70,3),(20,4),(50,5)]
    index=FactQueryIndex()
    for a,b in ((20,70),(0,20),(20,21),(50,90),(90,100)):
        assert index.timeline_rows('cpu',rows,a,b)==[row for row in rows if a<=row[0]<b]
        assert index.timeline_prior('cpu',rows,a) is next(
            (row for row in reversed(rows) if row[0]<=a),None)
    replaced=[(20,99)]
    assert index.timeline_rows('cpu',replaced,20,21)==replaced
    assert index.timeline_prior('cpu',replaced,20)==replaced[0]


def test_native_timeline_range_and_carry_share_one_registration():
    from perfsage.fact_point_kernel import LastPointIndex
    rows=[(i%83,i) for i in range(400,-1,-1)]
    index=FactQueryIndex()
    for a,b in ((0,83),(20,50),(20,21),(80,100),(40,40),(60,20)):
        assert index.timeline_rows('cpu',rows,a,b)==[row for row in rows if a<=row[0]<b]
        assert index.timeline_prior('cpu',rows,a) is next(
            (row for row in reversed(rows) if row[0]<=a),None)
    entry=index._last_points['cpu']
    if not isinstance(entry[2],LastPointIndex) or not hasattr(entry[2].library,'perfsage_point_range_query'):
        pytest.skip('native range kernel unavailable')
    assert 'cpu' not in index._points  # no second Python timestamp registration
    assert index.timeline_rows('cpu',rows,20.5,21.5)==[row for row in rows if 20.5<=row[0]<21.5]


def test_draw_index_borrows_exact_frame_ids_and_invalidates_replaced_rows():
    functions={'20':[dict(name='DrawFrames 7',start_ns=0,end_ns=10),
                     dict(name='DrawFrames 70',start_ns=0,end_ns=10),
                     dict(name='DrawFrames 7',start_ns=10,end_ns=20)]}
    index=FactQueryIndex()
    frames=index.frame_functions(functions)
    selected=frames.thread_draws('20')[7]
    assert selected==[functions['20'][0],functions['20'][2]]
    assert selected[0] is functions['20'][0]
    assert frames.thread_draws('20')[7] is selected
    functions['20']=[dict(name='DrawFrames 8',start_ns=1,end_ns=3)]
    assert 7 not in frames.thread_draws('20')
    assert frames.thread_draws('20')[8][0] is functions['20'][0]


def test_competitor_state_index_keeps_exact_runnable_windows_and_order():
    rows=[(30,40,'runnable'),(0,5,'sleep'),(10,25,'runnable'),(40,50,'running')]
    queries=[{'analysis_depth':'deep','investigation_profile':'runnable'}]*3
    windows=[(12,35),(0,50),(25,30)]
    items=[(i,a,b) for i,(a,b) in enumerate(windows)]
    expected=pipeline._plan_competitor_windows(queries,items,windows,rows)
    actual=pipeline._plan_competitor_windows(queries,items,windows,rows,FactQueryIndex(),'10')
    assert actual==expected


def test_large_nested_numpy_intersections_match_bruteforce():
    from perfsage.interval_ops import interval_pairs, _sweep_pairs
    rng=random.Random(62)
    functions=[(0,100000)]+[(i,i+1) for i in range(1,5000)]
    windows=[(rng.randrange(3000,5000),rng.randrange(5000,6000)) for _ in range(20)]
    expected=interval_pairs(functions,windows,'python')
    assert interval_pairs(functions,windows,'numpy')==expected
    assert _sweep_pairs([(0,10),(10,20),(0,10)],[(10,20),(0,10),(10,11)])==[
        (0,1),(1,0),(1,2),(2,1)]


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
    def query(facts, requests, backend, **options):
        batches.append([(r['start_time_us'], r['end_time_us']) for r in requests])
        return original(facts, requests, backend, **options)
    monkeypatch.setattr(pipeline, 'query_snapshot', query)
    investigation = pipeline._sleep_investigations(raw, 10, 0, 5_000_000, [], 'python', {}, {})
    assert batches == [[(0, 2000), (3000, 5000)]]
    blocker = investigation['top_blocker']
    assert blocker['contribution_ns'] == 4_000_000
    assert blocker['result']['states_ns']['running'] == 4_000_000
    assert [(r['start_ns'], r['end_ns']) for r in blocker['result']['functions']] == [
        (0, 2_000_000), (3_000_000, 5_000_000)]


def test_competitor_projections_share_one_batch_without_changing_totals():
    from perfsage.interval_ops import StateDurationOperator
    batches=[]
    rows=[(0,10,'running'),(10,20,'sleep'),(20,30,'running')]
    operator=StateDurationOperator(rows,pipeline.STATES)
    class RecordingOperator:
        def query(self,windows,backend):
            batches.append(windows)
            return operator.query(windows,backend)
    raw=dict(states={'10':[],'20':rows},priorities={'20':[(0,120)]},thread_names={'20':'worker'})
    plan=pipeline.CompetitorWindows([0],[(0,30)],[(0,10),(20,30)],[0,0])
    main,runnable=pipeline._measure_competitors(raw,'10',plan,[(0,30)],'python',lambda _:RecordingOperator())
    assert batches==[[(0,30),(0,10),(20,30)]]
    assert main[0][0]['running_ns']==runnable[0][20]['running_ns']==20
    assert main[0][0]['scheduler_priority']==120
