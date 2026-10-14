"""Real spawn queues under simultaneous case producers, without fork state."""
from pathlib import Path
from time import monotonic, sleep, perf_counter
import os
import multiprocessing
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import replace
import pytest


def queued_parser(task):
    source, _, limits = task
    root = Path(limits['gate_root'])
    (root / source['source_id']).write_text(str(os.getpid()))
    deadline = monotonic() + 60
    while not (root / 'release').exists():
        if monotonic() > deadline:
            raise TimeoutError('all configured parser slots did not start')
        sleep(.01)
    return source, {'threads': {}}, {'stage': 'parse'}


@pytest.mark.parametrize('workers', [4, 32])
def test_shared_spawn_pool_fills_capacity_from_case_threads(tmp_path, monkeypatch, workers):
    from perfsage.vnext import engine
    from perfsage.vnext.run_pipeline import AnalysisContext
    gate = tmp_path / 'gate'; gate.mkdir()
    run = tmp_path / 'run'; run.mkdir()
    sources = [dict(source_id=str(i), path=str(tmp_path / ('trace%d.ftrace' % i)),
                    sha256=str(i), status='observed') for i in range(workers)]
    monkeypatch.setattr(engine, 'discover_native_library', lambda: None)
    monkeypatch.setattr(engine, '_validated_source', lambda row: row)
    monkeypatch.setattr(engine, '_parse_cache_hit', lambda task: None)
    monkeypatch.setattr(engine, '_parse_source', queued_parser)
    from perfsage import parse_admission
    monkeypatch.setattr(parse_admission, 'settings', lambda *a, **k: {'slots': workers})
    # Pass the gate as a parser limit; no test closure enters the spawned process.
    class Submit:
        def __init__(self, pool): self.pool = pool
        def submit(self, function, task):
            source, cache, limits = task
            return self.pool.submit(function, (source, cache, dict(limits, gate_root=str(gate))))
    def forbidden_pool(**kwargs):
        raise AssertionError('case producer created a nested process pool')
    monkeypatch.setattr(engine, 'ProcessPoolExecutor', forbidden_pool)
    started = monotonic()
    with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context('spawn')) as pool:
        context = AnalysisContext(run, dict(run_id='run', sources=sources), {}, workers,
            'python', 'fingerprint', None, perf_counter(), parse_executor=Submit(pool))
        with ThreadPoolExecutor(max_workers=2) as producers:
            halves = [sources[:workers//2], sources[workers//2:]]
            pending = [producers.submit(engine._parse_staged_source_batch,
                replace(context, workers=len(rows), manifest=dict(context.manifest, sources=rows)))
                for rows in halves]
            try:
                while len(list(gate.iterdir())) < workers and monotonic()-started < 60:
                    sleep(.02)
                assert len(list(gate.iterdir())) == workers
                pids = {p.read_text() for p in gate.iterdir()}
                assert len(pids) == workers
            finally:
                (gate / 'release').touch()
            results = [future.result(timeout=60) for future in pending]
            assert [[row[0]['source_id'] for row in result.parsed] for result in results] == [
                [row['source_id'] for row in rows] for rows in halves]
            # Another batch borrows live children instead of paying startup again.
            warm = engine._parse_staged_source_batch(context)
            assert len(warm.parsed) == workers
            assert {p.read_text() for p in gate.iterdir() if p.name != 'release'} <= pids
    print('spawn capacity=%d cold_and_warm_s=%.3f' % (workers, monotonic()-started))


def test_case_owner_creates_one_spawn_pool_before_producers(tmp_path, monkeypatch):
    import threading
    from perfsage.vnext import engine
    from test_case_execution_pipeline import make_run
    run, _ = make_run(tmp_path)
    actual = engine.ProcessPoolExecutor
    calls = []
    def create(**kwargs):
        assert threading.current_thread() is threading.main_thread()
        assert kwargs['mp_context'].get_start_method() == 'spawn'
        calls.append(kwargs['max_workers'])
        return actual(**kwargs)
    monkeypatch.setattr(engine, 'ProcessPoolExecutor', create)
    result = engine.analyze_run(run, workers=3, backend='python')
    assert result['case_batch_execution']['completed'] == 2
    assert calls == [3]
