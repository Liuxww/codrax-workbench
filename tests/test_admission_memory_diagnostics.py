"""Admission uses measured tree USS, not a per-unit memory multiplication."""
import pytest
from pathlib import Path

from perfsage import parse_admission
from perfsage.vnext.run_control import admission_memory_status, memory_headroom, sample_memory_headroom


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
    status=dict(observed,budget_bytes=118*gib,root_pid=99)
    assert sample_memory_headroom(Path('run'),43)==(allowed,status)
    assert sampled==[99]
    assert memory_headroom(Path('run'),43) is allowed
    assert admission_memory_status(Path('run'),43)==status


def test_unbudgeted_gate_does_not_sample_tree(monkeypatch):
    monkeypatch.setattr(parse_admission,'settings',lambda *args,**kwargs:{})
    monkeypatch.setattr(parse_admission,'memory_observation',lambda *_:pytest.fail('unexpected USS sample'))
    assert sample_memory_headroom(Path('run'),43)==(True,{})
