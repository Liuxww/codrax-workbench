"""Memory diagnostics must preserve computation and ownership semantics."""
from types import SimpleNamespace
import psutil
import pytest
from perfsage.memory_observation import MemoryObservation


@pytest.fixture(autouse=True)
def enable_diagnostics(monkeypatch):
    monkeypatch.setenv('PERFSAGE_PERFORMANCE_DIAGNOSTICS','1')


def test_default_observation_does_not_sample_when_disabled(monkeypatch):
    monkeypatch.delenv('PERFSAGE_PERFORMANCE_DIAGNOSTICS',raising=False)
    monkeypatch.setattr(psutil,'Process',lambda pid:pytest.fail('unexpected sample'))
    MemoryObservation('execute').mark('loaded')


def test_timed_stage_reports_thread_and_process_boundaries_without_uss(monkeypatch,caplog):
    monkeypatch.delenv('PERFSAGE_PERFORMANCE_DIAGNOSTICS',raising=False)
    samples=iter([1024,1280])
    counters=iter([SimpleNamespace(read_bytes=21,write_bytes=78),SimpleNamespace(read_bytes=44,write_bytes=91)])
    monkeypatch.setattr(psutil,'Process',lambda pid:SimpleNamespace(
        pid=pid,memory_info=lambda:SimpleNamespace(rss=next(samples)),io_counters=lambda:next(counters)))
    observer=MemoryObservation('stage-test','a',full=False,timing=True)
    observer.mark('start')
    observer.mark('projected')
    assert 'phase=projected' in caplog.text and 'thread_cpu_s=' in caplog.text and 'wall_s=' in caplog.text
    assert 'rss_bytes=1280 rss_delta_bytes=256' in caplog.text
    assert 'process_read_bytes=23 process_write_bytes=13' in caplog.text


def test_memory_snapshot_reports_process_scope_and_delta(monkeypatch, caplog):
    samples = iter([1000, 1600])
    process = SimpleNamespace(pid=42, memory_info=lambda: SimpleNamespace(rss=next(samples)),
                              memory_full_info=lambda: SimpleNamespace(uss=700))
    monkeypatch.setattr(psutil, 'Process', lambda pid: process)
    observer = MemoryObservation('execute', 'unit-a')
    observer.mark('loaded')
    observer.mark('released')
    assert 'scope=process' in caplog.text
    assert 'rss_delta_bytes=600' in caplog.text
    assert 'uss_bytes=700' in caplog.text
    assert 'unit=unit-a' in caplog.text


def test_missing_private_measurement_is_explicit(monkeypatch, caplog):
    def denied():
        raise psutil.AccessDenied(42)
    process = SimpleNamespace(pid=42, memory_info=lambda: SimpleNamespace(rss=1000),
                              memory_full_info=denied)
    monkeypatch.setattr(psutil, 'Process', lambda pid: process)
    MemoryObservation('execute').mark('loaded')
    assert 'uss_bytes=None' in caplog.text
    assert 'rss_bytes=1000' in caplog.text


def test_sampling_failure_is_nonfatal_and_not_zero(monkeypatch, caplog):
    def denied(pid):
        raise psutil.AccessDenied(pid)
    monkeypatch.setattr(psutil, 'Process', denied)
    MemoryObservation('execute').mark('released')
    assert 'memory_sample=unavailable' in caplog.text
    assert 'rss_bytes=0' not in caplog.text


def test_logging_failure_does_not_escape(monkeypatch):
    import perfsage.memory_observation as observation
    def broken(*args, **kwargs):
        raise OSError('diagnostic log unavailable')
    monkeypatch.setattr(observation.LOG, 'warning', broken)
    MemoryObservation('execute', 'unit').mark('released')


def test_rss_only_control_sample_is_explicit_and_does_not_disable_default_uss(monkeypatch, caplog):
    calls = []
    process = SimpleNamespace(pid=42, memory_info=lambda: SimpleNamespace(rss=1000),
                              memory_full_info=lambda: (calls.append(True) or SimpleNamespace(uss=700)))
    monkeypatch.setattr(psutil, 'Process', lambda pid: process)
    MemoryObservation('control', full=False).mark('reserved')
    assert calls == []
    assert 'rss_bytes=1000' in caplog.text and 'uss_sampling=rss_only' in caplog.text
    caplog.clear()
    MemoryObservation('execute').mark('computed')
    assert calls == [True]
    assert 'uss_bytes=700' in caplog.text and 'uss_sampling=full' in caplog.text
