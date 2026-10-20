"""Lease liveness probes must never signal a Windows process."""
import os
import pytest
from perfsage.stage_cache_vnext import StageCache


@pytest.mark.parametrize('pid',[None,'invalid',0,-1])
def test_invalid_pid_does_not_probe_a_process_group(pid,monkeypatch):
    monkeypatch.setattr(os,'kill',lambda *args:pytest.fail('invalid PID sent a signal'))
    assert not StageCache._process_alive(pid)


@pytest.mark.skipif(os.name!='nt',reason='Windows read-only process handle contract')
def test_windows_current_process_probe_never_sends_ctrl_c(monkeypatch):
    monkeypatch.setattr(os,'kill',lambda *args:pytest.fail('Windows liveness sent a signal'))
    assert StageCache._process_alive(os.getpid())
    assert not StageCache._process_alive(0xffffffff)
