"""Public query equivalence and replaceable evidence/interval contracts."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from perfsage import trace_pipeline_vnext as pipeline


def test_function_state_details_read_one_window_and_keep_half_open_clipping(monkeypatch):
    from types import SimpleNamespace
    raw = {'states': {'10': [(0, 10, 'running', 1, 2, 0),
                             (10, 20, 'runnable', 2, 3, None),
                             (20, 30, 'sleep', 3, 4, None)]}}
    function = dict(id=1, name='sqlite3_step', start_ns=0, end_ns=30)
    thread = SimpleNamespace(tid='10', functions=[function], selected={0: [0]},
                             values={(0, 0): [5, 10, 5, 0, 0, 0]}, native_batch=None)
    window = SimpleNamespace(runtime=SimpleNamespace(raw=raw), thread=thread,
                             local=0, start_ns=5, end_ns=25)
    reads = []
    original = pipeline.state_rows_in_window
    def read(*args):
        reads.append(args[2:])
        return original(*args)
    monkeypatch.setattr(pipeline, 'state_rows_in_window', read)
    calls = pipeline._query_function_calls(window)
    assert reads == [(5, 25)]
    assert calls[0]['state_intervals_ns'] == {
        'running': [[5, 10]], 'runnable': [[10, 20]], 'sleep': [[20, 25]],
        'd': [], 'io': []}
    assert calls[0]['start_ns'] == 5 and calls[0]['end_ns'] == 25


def facts():
    return dict(
        states={'10': [(0, 20_000_000, 'running', 1, 2, 0),
                       (20_000_000, 40_000_000, 'runnable', 2, 3, None),
                       (40_000_000, 60_000_000, 'sleep', 3, 4, None),
                       (60_000_000, 80_000_000, 'd', 4, 5, None),
                       (80_000_000, 100_000_000, 'io', 5, 6, None)],
                '20': [(0, 100_000_000, 'running', 7, 8, 0)]},
        functions={'10': [dict(id=1, parent_id=None, name='Choreographer#doFrame 7',
                              start_ns=0, end_ns=100_000_000, marker_complete=True),
                          dict(id=2, parent_id=1, name='decodeImage',
                               start_ns=5_000_000, end_ns=15_000_000, marker_complete=True)],
                   '20': [dict(id=3, parent_id=None, name='DrawFrames 7',
                               start_ns=0, end_ns=100_000_000, marker_complete=True)]},
        quality={'scheduler': 'complete'}, thread_names={'10': 'main', '20': 'RenderThread'},
        thread_process_ids={'10': 10, '20': 10}, wakes={},
        priorities={'10': [(0, 120, 1)], '20': [(0, 130, 7)]},
        first_ns=0, last_ns=100_000_000,
        cpu_frequencies={'0': [(0, 1000, 9), (50_000_000, 1500, 10)]},
        cpu_frequency_limits={'0': [(0, 500, 2000, 11)]},
        interrupt_intervals=[dict(cpu=0, start_ns=1_000_000, end_ns=3_000_000,
                                  family='irq', vector='1')],
        cpu_idle_intervals=[dict(cpu=0, start_ns=25_000_000, end_ns=30_000_000)],
        thread_lifecycles={'10': [dict(start_ns=0, end_ns=100_000_000)]},
        blocked_reasons={'10': [dict(timestamp_ns=65_000_000, caller='mutex_lock',
                                    wait_start_ns=60_000_000, wait_end_ns=80_000_000)]},
        filemap_events=[dict(timestamp_ns=85_000_000, issuer_tid=10,
                             dev='123:456', ino='0x123')],
        binder_events=[dict(timestamp_ns=45_000_000, emitter_tid=10, dest_thread=20)],
        binder_pairs={'pairs': [dict(start_ns=40_000_000, end_ns=60_000_000,
                                    sender_tid=10, receiver_tid=20)], 'ambiguous': []},
        network_requests=[dict(id='network', thread_id=20, start_ns=0, end_ns=100_000_000,
                               relationship=dict(waiting_thread_id=10, intervals=[
                                   dict(start_ns=0, end_ns=100_000_000)]))])


def requests():
    profiles = ['all', 'running', 'runnable', 'sleep', 'd', 'io', 'unknown']
    queries = [dict(thread_id=10, start_time_us=0, end_time_us=100000,
                    investigation_profile=profile, max_wakeup_nodes=8,
                    include_frame_trace=True, frame_vsync_id=7) for profile in profiles]
    queries.append(dict(queries[0], analysis_depth='shallow'))
    # Interleaved threads and overlapping windows must retain request order.
    queries.extend([dict(queries[0], thread_id=20, start_time_us=10000, end_time_us=90000),
                    dict(queries[0], start_time_us=10000, end_time_us=50000)])
    return queries


def output_cases():
    return {backend: pipeline.query_snapshot(facts(), requests(), backend)
            for backend in ('python', 'numpy')}


def digests():
    return {name: hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                            separators=(',', ':')).encode('utf-8')).hexdigest()
            for name, value in output_cases().items()}


def test_complete_query_results_match_before_refactor():
    expected = json.loads(Path(__file__).with_name('fixtures').joinpath(
        'fact_query_refactor_golden.json').read_text(encoding='utf-8'))
    assert digests() == expected


def test_timeline_and_render_indexes_match_retired_scan_semantics(monkeypatch):
    from collections import defaultdict
    from perfsage.fact_query_index import FactQueryIndex
    from perfsage.frame_function_index import FrameFunctionIndex
    from perfsage.aosp_frame_identity import frame_id
    indexed=output_cases()
    monkeypatch.setattr(FactQueryIndex,'timeline_rows',
        lambda self,family,rows,a,b:[row for row in rows if a<=row[0]<b])
    monkeypatch.setattr(FactQueryIndex,'timeline_prior',
        lambda self,family,rows,bound:next((row for row in reversed(rows) if row[0]<=bound),None))
    def scanned_draws(self,tid):
        groups=defaultdict(list)
        for row in self.functions.get(tid,[]):
            identity=frame_id(row.get('name'),render=True)
            if identity is not None:groups[identity].append(row)
        return groups
    monkeypatch.setattr(FrameFunctionIndex,'thread_draws',scanned_draws)
    original=FactQueryIndex.span_rows
    def span(self,family,rows,tid,a,b,**kwargs):
        if family[0]=='render-functions':
            return [row for row in rows if row['start_ns']<b and row['end_ns']>a]
        return original(self,family,rows,tid,a,b,**kwargs)
    monkeypatch.setattr(FactQueryIndex,'span_rows',span)
    scanned=output_cases()
    assert scanned==indexed
    # Frozen historic digests are deliberately not rewritten by this test.


def test_new_collector_extends_results_without_changing_query_or_existing_facts(monkeypatch):
    before = pipeline.query_snapshot(facts(), requests(), 'python')
    seen = []

    def collect(window, evidence):
        seen.append(window.position)
        evidence.additional['extension_evidence'] = dict(start_ns=window.start_ns,
                                                        thread_id=int(window.thread.tid))

    monkeypatch.setattr(pipeline, '_WINDOW_EVIDENCE_COLLECTORS',
                        pipeline._WINDOW_EVIDENCE_COLLECTORS + (collect,))
    after = pipeline.query_snapshot(facts(), requests(), 'python')
    assert sorted(seen) == list(range(len(requests())))
    for query, original, extended in zip(requests(), before, after):
        assert extended.pop('extension_evidence') == dict(start_ns=query['start_time_us'] * 1000,
                                                         thread_id=query['thread_id'])
        assert extended == original


def test_interval_operator_can_be_replaced_without_subclassing_and_is_reused(monkeypatch):
    raw = facts()
    queries = [dict(thread_id=10, start_time_us=left, end_time_us=right,
                    analysis_depth='shallow') for left, right in [(0, 10000), (5000, 15000)]]
    before = pipeline.query_snapshot(deepcopy(raw), queries, 'python')
    original = pipeline.StateDurationOperator
    created, batches = [], []

    class Operator:
        def __init__(self, rows, states):
            self.delegate = original(rows, states)
            created.append(self)

        def query(self, windows, backend):
            batches.append(list(windows))
            return self.delegate.query(windows, backend)

    monkeypatch.setattr(pipeline, 'StateDurationOperator', Operator)
    assert pipeline.query_snapshot(raw, queries, 'python') == before
    assert len(created) == 1
    assert len(batches) == 2  # one batch for totals and one for intersecting calls
    assert batches[0] == [(0, 10_000_000), (5_000_000, 15_000_000)]


@pytest.mark.parametrize('change, message', [
    ({'thread_id': True}, 'positive integer'),
    ({'thread_id': 0}, 'positive integer'),
    ({'end_time_us': 0}, 'end must exceed start'),
    ({'max_wakeup_nodes': 0}, 'node budget positive'),
    ({'max_wakeup_depth': -1}, 'depth must be nonnegative'),
])
def test_invalid_request_batch_fails_before_interval_work(monkeypatch, change, message):
    def unexpected(*args):
        pytest.fail('invalid batch must not query or collect partial evidence')

    monkeypatch.setattr(pipeline, 'StateDurationOperator', unexpected)
    valid = dict(thread_id=10, start_time_us=0, end_time_us=100000)
    with pytest.raises(ValueError, match=message):
        pipeline.query_snapshot(facts(), [valid, dict(valid, **change)], 'python')
