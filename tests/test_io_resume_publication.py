"""Cached rendering and metadata commits retain the same fencing semantics."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event
from pathlib import Path

import pytest

from perfsage import native_unit,report_recovery
from perfsage.vnext import window_tasks,engine
from test_native_parallel_1_sources_scopes import _config,FACT_TRACE


def test_cached_report_rebuild_uses_saved_result_without_native_or_extra_result_write(tmp_path,monkeypatch):
    workspace=tmp_path/'control';trace=tmp_path/'trace.ftrace';trace.write_bytes(FACT_TRACE.read_bytes())
    task=window_tasks.submit_trace_task(workspace,'cached',[str(trace)],configuration=_config(),
        storage={'results':str(tmp_path/'results'),'control':str(workspace)})
    status=window_tasks.execute_window_task(workspace,task['run_id'],defer_retention=True)
    assert status['status']=='completed'
    run=Path(status['artifacts']['analysis.json']).parent
    report=Path(status['artifacts']['report.html']);report.unlink()
    original=(run/'analysis.json').read_bytes();held=False;sync=report_recovery.os.fsync
    @contextmanager
    def guard():
        nonlocal held
        held=True
        try:yield
        finally:held=False
    def fsync(fd):assert not held;return sync(fd)
    def unexpected(*a,**kw):raise AssertionError('cached result invoked native computation')
    monkeypatch.setattr(report_recovery.os,'fsync',fsync)
    monkeypatch.setattr(native_unit,'execute',unexpected)
    monkeypatch.setattr(native_unit,'execute_owned',unexpected)
    result=engine.analyze_run(run,resume=True,publication_guard=guard)
    assert result['status']=='succeeded' and report.is_file()
    assert (run/'analysis.json').read_bytes()==original
    assert not list(run.glob('.publication-*'))


def test_slow_metadata_sync_does_not_block_cancel_and_old_index_survives(tmp_path,monkeypatch):
    from perfsage.vnext.task_publication import PublicationGate
    path=tmp_path/'native-unit-order.json';path.write_text('old',encoding='utf8')
    entered=Event();release=Event();cancel=Event();sync=report_recovery.os.fsync
    def fsync(fd):entered.set();assert release.wait(5);sync(fd)
    def check():
        if cancel.is_set():raise native_unit.NativeUnitCancelled('cancelled')
    monkeypatch.setattr(report_recovery.os,'fsync',fsync)
    gate=PublicationGate(tmp_path,'task')
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(report_recovery.fenced_json,path,{'receipts':[]},gate.hold,check)
        try:
            assert entered.wait(3)
            with PublicationGate(tmp_path,'task').hold(timeout_seconds=.1):cancel.set()
        finally:release.set()
        with pytest.raises(native_unit.NativeUnitCancelled):future.result(timeout=3)
    assert path.read_text()=='old' and not list(tmp_path.glob('*.tmp'))


def test_device_lock_io_failure_is_not_retried_as_contention(tmp_path,monkeypatch):
    import errno
    from perfsage.vnext import io_writers
    @contextmanager
    def failed(*a,**kw):
        try:raise OSError(errno.EIO,'device failure')
        except OSError as error:raise TimeoutError('lock failed') from error
        yield
    monkeypatch.setattr(io_writers.PublicationGate,'hold',failed)
    with pytest.raises(TimeoutError) as caught:
        with io_writers.disk_writer(tmp_path,tmp_path):pass
    assert caught.value.__cause__.errno==errno.EIO
