"""Slow maintenance/dispatch work must not occupy runtime control locks."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from test_workbench_scheduler import store,job
from perfsage.workbench.scheduler import Scheduler
from perfsage.workbench import result_cleanup


def test_slow_dispatch_turn_leaves_control_guard_available(store,monkeypatch):
    scheduler=Scheduler(store);scheduler.started=True
    entered,release=Event(),Event()
    def slow():
        entered.set();assert release.wait(5)
    monkeypatch.setattr(scheduler,'_poll',slow)
    monkeypatch.setattr(scheduler,'_queue',lambda kind:[])
    monkeypatch.setattr(scheduler.result_cleanup,'tick',lambda:None)
    monkeypatch.setattr(scheduler.control_intents,'deliver_cancellations',lambda:None)
    monkeypatch.setattr(scheduler.gap_collection,'kick',lambda:None)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(scheduler.tick)
        try:
            assert entered.wait(3)
            assert scheduler.guard.acquire(timeout=.2)
            scheduler.guard.release()
        finally:release.set()
        future.result(timeout=3)


def test_shared_cleanup_is_deferred_while_task_is_active(store,monkeypatch):
    job(store,'live',status='running')
    def forbidden(*args,**kwargs):raise AssertionError('maintenance entered active analysis')
    monkeypatch.setattr(result_cleanup,'completed_run_plans',forbidden)
    monkeypatch.setattr('perfsage.workbench.version_lifecycle.cleanup_finished',forbidden)
    result_cleanup.cleanup_completed(store)


def test_plain_and_extended_publication_paths_share_one_os_lock(tmp_path):
    from pathlib import Path
    import pytest
    from perfsage.stage_cache_vnext import _native_path
    from perfsage.vnext.task_publication import PublicationGate
    plain=PublicationGate(tmp_path,'shared')
    extended=PublicationGate(Path(_native_path(tmp_path)),'shared')
    with plain.hold():
        with plain.hold():pass  # Existing same-owner reentrancy is unchanged.
        with pytest.raises(TimeoutError):
            with extended.hold(timeout_seconds=.05):pass
    with extended.hold(timeout_seconds=.2):pass
