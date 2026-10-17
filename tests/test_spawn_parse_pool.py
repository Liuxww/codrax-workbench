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
