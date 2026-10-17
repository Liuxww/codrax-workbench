from copy import deepcopy
import json
import logging
from pathlib import Path
import pytest

from perfsage.report_recovery import ReportState, atomic_text


def plain(name):
    return {"trace_path_id": "trace", "function_name": name, "function_cost": 30,
            "app_name": "app", "test_scene_name": "case", "atom_scene_operation": "step"}


def structured():
    return {"perfsage_context": json.loads((Path(__file__).parents[1] /
        "examples/perfsage_context_internal.json").read_text(encoding="utf-8"))}


class Workflow:
    def __init__(self):
        self.calls = []
        self.fail = False

    def run(self, rows, **kwargs):
        self.calls.append(deepcopy(rows))
        if self.fail:
            raise RuntimeError("intentional test failure")
        return {"solutions": []}
















def test_atomic_write_failure_keeps_last_readable_report(tmp_path, monkeypatch):
    path = tmp_path / "report.html"
    atomic_text(path, "old report")
    def fail(*args):
        raise OSError("simulated replace failure")
    monkeypatch.setattr("perfsage.report_recovery.os.replace", fail)
    with pytest.raises(OSError):
        atomic_text(path, "new report")
    assert path.read_text(encoding="utf-8") == "old report"
    assert not list(tmp_path.glob("*.tmp"))




