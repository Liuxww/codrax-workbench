import logging
import threading

from perfsage.task_watchdog import TaskWatchdog


def test_stall_diagnostic_reports_phase_and_stack_without_locals(caplog):
    caplog.set_level(logging.INFO, logger='perfsage.pipeline')
    watchdog=TaskWatchdog('case-test',interval=100,stall_seconds=1)
    with watchdog:
        watchdog.update('trace_evidence',checkpoint='scan')
        watchdog.changed-=2
        watchdog.last_warning-=2
        watchdog.emit()
        assert 'status=stalled' in caplog.text
        assert 'phase=trace_evidence' in caplog.text
        assert 'last_checkpoint=scan' in caplog.text
        assert 'thread_stacks=' in caplog.text
        assert 'test_stall_diagnostic' in caplog.text
        count=caplog.text.count('status=stalled')
        watchdog.emit()
        assert caplog.text.count('status=stalled')==count
    assert not watchdog.worker.is_alive()


def test_progress_resets_stall_timer(caplog):
    watchdog=TaskWatchdog('case',stall_seconds=1)
    watchdog.owner=threading.get_ident()
    watchdog.changed-=10
    watchdog.update('analysis',checkpoint='scan')
    watchdog.emit()
    assert 'status=stalled' not in caplog.text
