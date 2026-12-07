"""Exercise stage observations through the actual native ABI."""
from contextlib import nullcontext
import os
from pathlib import Path
import subprocess
import sys
import pytest
from perfsage import native_unit
from perfsage.vnext.native_checkpoints import _save_outcome
from test_native_unit_error_context import request


def test_execute_reduce_and_free_emit_memory_stages(tmp_path, capfd, caplog, monkeypatch):
    monkeypatch.setenv('PERFSAGE_PERFORMANCE_DIAGNOSTICS', '1')
    data = request(tmp_path)
    outcome = native_unit.execute(data)
    reference = _save_outcome(tmp_path / 'receipts', data, outcome, nullcontext, lambda: False)
    result = native_unit.reduce(dict(schema='native-analysis-unit-reduce/1', receipts=[reference],
        frozen_input=dict(manifest=data['manifest'], kind='trace',
            analysis_fingerprint=data['analysis_fingerprint'], implementation=data['implementation'])))
    assert result['run_id'] == data['manifest']['run_id']
    logs = capfd.readouterr().err
    for stage in ('trace_loaded', 'frames_and_scopes_planned', 'query_session_created',
                  'initial_queries_measured', 'root_causes_investigated', 'population_rounds_complete',
                  'result_composed', 'locals_released', 'receipts_reduced', 'result_serialized',
                  'request_and_locals_released', 'buffer_released'):
        assert 'stage=' + stage in logs
    assert 'scope=process' in logs
    assert 'rss_bytes=' in logs
    assert '[native_thread_work]' in logs
    assert 'thread_cpu_ms=' in logs
    assert 'memory_stage operation=' in caplog.text
    assert 'memory' not in outcome['diagnostics']


def test_rejected_request_still_reports_scope_exit(tmp_path, capfd, monkeypatch):
    monkeypatch.setenv('PERFSAGE_PERFORMANCE_DIAGNOSTICS', '1')
    data = request(tmp_path)
    data['analysis_unit_identity'] = ''
    with pytest.raises(native_unit.NativeUnitRejected, match='stage=configuration: invalid analysis_unit_identity'):
        native_unit.execute(data)
    logs = capfd.readouterr().err
    assert 'stage=locals_released' in logs
    assert 'stage=request_and_locals_released' in logs
    assert 'stage=buffer_released' in logs


def test_default_logs_keep_wall_time_and_failure_without_performance_samples(tmp_path, capfd, caplog, monkeypatch):
    monkeypatch.delenv('PERFSAGE_PERFORMANCE_DIAGNOSTICS', raising=False)
    data = request(tmp_path)
    native_unit.execute(data)
    data['analysis_unit_identity'] = ''
    with pytest.raises(native_unit.NativeUnitRejected, match='stage=configuration: invalid analysis_unit_identity'):
        native_unit.execute(data)

    logs = capfd.readouterr().err
    assert 'phase=load_sources status=completed elapsed_ms=' in logs
    assert '[native_source_load]' in logs and 'wall_ms=' in logs
    assert 'phase=configuration status=failed' in logs
    assert '[native_memory]' not in logs
    assert '[native_thread_work]' not in logs
    assert 'thread_cpu_ms=' not in logs
    assert 'memory_stage operation=' not in caplog.text


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows standard handle lifetime')
def test_native_diagnostics_follow_current_stderr_without_touching_files(tmp_path):
    script = '''
from pathlib import Path
import ctypes, msvcrt, os, sys
from ctypes import wintypes
root = Path(sys.argv[1])
kernel = ctypes.WinDLL('kernel32', use_last_error=True)
kernel.GetStdHandle.argtypes = (wintypes.DWORD,)
kernel.GetStdHandle.restype = wintypes.HANDLE
kernel.SetStdHandle.argtypes = (wintypes.DWORD, wintypes.HANDLE)
kernel.SetStdHandle.restype = wintypes.BOOL
stderr = wintypes.DWORD(-12).value
saved_fd = os.dup(2)
first = (root/'first.log').open('w+b')
second = (root/'second.log').open('w+b')
try:
    os.dup2(first.fileno(), 2)
    assert kernel.SetStdHandle(stderr, msvcrt.get_osfhandle(2))
    from perfsage import native_unit
    from test_native_unit_error_context import request
    data = request(root)
    native_unit.execute(data)
    first.flush(); first.seek(0); saved = first.read()
    assert b'[native_memory]' in saved and b'[native_phase]' in saved
    os.dup2(second.fileno(), 2)
    data['analysis_unit_identity'] = ''
    def reject():
        try:
            native_unit.execute(data)
        except native_unit.NativeUnitRejected as error:
            assert 'stage=configuration: invalid analysis_unit_identity' in str(error), str(error)
        else:
            raise AssertionError('invalid configuration was accepted')
    reject()
    first.flush(); first.seek(0)
    assert first.read() == saved, 'native logs reached a previous stderr destination'
    first.close()
    with (root/'checkpoint-sentinel.json').open('w+b') as victim:
        victim.write(b'{"checkpoint":"unchanged"}'); victim.flush()
        reject(); victim.seek(0)
        assert victim.read() == b'{"checkpoint":"unchanged"}', 'native diagnostics corrupted another file'
    second.flush(); second.seek(0); logs = second.read()
    for stage in (b'locals_released', b'request_and_locals_released', b'buffer_released'):
        assert b'stage=' + stage in logs
    assert b'[native_phase]' in logs
finally:
    os.dup2(saved_fd, 2)
    assert kernel.SetStdHandle(stderr, msvcrt.get_osfhandle(2))
    os.close(saved_fd)
    first.close(); second.close()
'''
    completed = subprocess.run([sys.executable, '-B', '-c', script, str(tmp_path)],
                               capture_output=True, text=True,
                               cwd=Path(__file__).parent,
                               env=dict(os.environ, PERFSAGE_PERFORMANCE_DIAGNOSTICS='1'))
    assert completed.returncode == 0, completed.stderr


def test_non_object_request_keeps_native_validation():
    for value in (None, [], 7):
        with pytest.raises(native_unit.NativeUnitRejected):
            native_unit.execute(value)
