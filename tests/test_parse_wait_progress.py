"""A slow parser stays observable without pretending another source completed."""
from concurrent.futures import Future
from time import perf_counter
import json

from perfsage.vnext import engine, tasks
from perfsage.vnext.run_pipeline import AnalysisContext


def test_wait_heartbeat_keeps_completion_count_and_refills_pool(tmp_path, monkeypatch):
    run = tmp_path / 'run'
    run.mkdir()
    sources = [dict(source_id=str(i), path=str(tmp_path / ('trace%d.ftrace' % i)),
                    sha256=str(i), status='observed') for i in range(3)]
    context = AnalysisContext(run, dict(run_id='run', sources=sources,
        _parse_progress_offset=11, _parse_progress_total=17), {}, 2,
        'python', 'fingerprint', None, perf_counter())
    submitted = []
    heartbeats = []

    class Pool:
        def __init__(self, **kwargs):
            assert kwargs['max_workers'] == 2
            assert kwargs['mp_context'].get_start_method() == 'spawn'
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def submit(self, function, task):
            future = Future()
            submitted.append((future, task))
            return future

    def controlled_wait(futures, **kwargs):
        assert kwargs['timeout'] == 10
        if not heartbeats:
            heartbeats.append(True)
            return set(), set(futures)
        # Before completing another source, the preceding heartbeat is
        # already visible through the same public projection as the console.
        if len(heartbeats) == 1:
            projected = tasks.task_progress(tmp_path, 'run')
            assert projected['finished'] == 11
            assert projected['total'] == 17
            assert projected['in_flight'] == 2
            assert projected['queued'] == 1
            assert projected['current_file'] == 'trace0.ftrace'
            heartbeats.append(True)
        future = next(iter(futures))
        task = next(task for candidate, task in submitted if candidate is future)
        future.set_result((task[0], {'threads': {}}, dict(stage='parse')))
        return {future}, set(futures) - {future}

    monkeypatch.setattr(engine, 'discover_native_library', lambda: None)
    monkeypatch.setattr(engine, '_validated_source', lambda row: row)
    monkeypatch.setattr(engine, '_parse_cache_hit', lambda task: None)
    monkeypatch.setattr(engine, 'ProcessPoolExecutor', Pool)
    monkeypatch.setattr(engine, 'wait', controlled_wait)
    result = engine._parse_staged_source_batch(context)
    assert [row[0]['source_id'] for row in result.parsed] == ['0', '1', '2']
    assert len(submitted) == 3
    events = [json.loads(line) for line in (run / 'events.jsonl').read_text().splitlines()]
    assert [row['finished'] for row in events] == [11, 11, 12, 13, 14, 14]
    assert events[1]['event'] == 'heartbeat'
    assert all(row['status'] == 'running' for row in events)


def test_sys_worker_reports_cache_admission_snapshot_and_store_without_cache_key_change(tmp_path,monkeypatch):
    steps=[]
    class Progress:
        def __init__(self,stage,**fields):
            assert stage=='sys_parse' and fields['current_file']=='trace.sys'
            assert fields['worker_pid']>0
            self.step=fields['step'];steps.append(self.step)
        def __enter__(self):return self
        def update(self,**fields):self.step=fields['step'];steps.append(self.step)
        def __exit__(self,*args):return False
    monkeypatch.setattr(engine,'PhaseProgress',Progress)
    path=tmp_path/'trace.sys';path.write_bytes(b'test')
    source=dict(source_id='test',status='observed',format='openharmony_sys',
                path=str(path),sha256='fixture')
    def snapshot(*args):
        assert steps[-1]=='snapshot'
        return dict(event_count=1)
    monkeypatch.setattr(engine,'_snapshot_source',snapshot)
    limits=dict(max_bytes=100,max_events=100,lexer_backend='python')
    cold=engine._parse_source((source,str(tmp_path/'cache.sqlite'),limits))
    assert cold[2]['status']=='succeeded'
    assert steps==['cache_lookup_or_lease','snapshot','cache_store']
    steps.clear()
    warm=engine._parse_source((source,str(tmp_path/'cache.sqlite'),limits))
    assert warm[2]['cache_hit'] and warm[0]==cold[0] and warm[1]==cold[1]
    assert steps==['cache_lookup_or_lease']
