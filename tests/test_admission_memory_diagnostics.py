"""Admission uses measured tree USS, not a per-unit memory multiplication."""
import pytest
from pathlib import Path

from perfsage import parse_admission
from perfsage.vnext.run_control import admission_memory_status, memory_headroom


@pytest.mark.parametrize('uss,complete,available,allowed', [
    (13, True, 80, True),
    (118, True, 80, False),
    (13, False, 80, False),
    (13, True, 0, False),
])
def test_memory_gate_and_wait_diagnostics_use_same_tree_sample(monkeypatch,uss,complete,available,allowed):
    gib=1024**3
    monkeypatch.setattr(parse_admission,'settings',lambda *args,**kwargs:dict(memory_bytes=118*gib,root_pid=99))
    observed=dict(uss_bytes=uss*gib,available_bytes=available*gib,
                  memory_sample_complete=complete,unmeasured_processes=0 if complete else 1)
    sampled=[]
    def sample(root_pid):
        sampled.append(root_pid)
        return observed
    monkeypatch.setattr(parse_admission,'memory_observation',sample)
    assert memory_headroom(Path('run'),43) is allowed
    assert admission_memory_status(Path('run'),43)==dict(observed,budget_bytes=118*gib,root_pid=99)
    assert sampled==[99,99]
