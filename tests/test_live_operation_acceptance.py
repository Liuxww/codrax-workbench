import copy
import sys

import pytest

from examples.service_generate_e2e_fixture import build_service_generate_inputs
from perfsage.live_operation_acceptance import (
    LiveOperationAcceptanceError,
    run_live_operation_acceptance,
    verify_live_operation_context,
)


def _context():
    return copy.deepcopy(build_service_generate_inputs()["operation_context"])


def test_live_operation_context_is_consumed_and_reconciled():
    result = verify_live_operation_context(_context())
    assert result["status"] == "PASS"
    assert result["source_counts"]["target"]["jank_frames"] > 0
    assert result["operation_pair_count"] > 0


def test_duplicate_real_jank_key_is_rejected():
    payload = _context()
    payload["target"]["jank_frames"].append(copy.deepcopy(payload["target"]["jank_frames"][0]))
    with pytest.raises(LiveOperationAcceptanceError, match="TARGET_JANK_KEYS_NOT_UNIQUE"):
        verify_live_operation_context(payload)


def test_gate_invokes_zero_argument_provider_inside_engineering_tree(tmp_path, monkeypatch):
    module = tmp_path / "real_operation_adapter.py"
    module.write_text(
        "calls = []\n"
        "def fetch_operation_context():\n"
        "    calls.append(True)\n"
        "    from examples.service_generate_e2e_fixture import build_service_generate_inputs\n"
        "    return build_service_generate_inputs()['operation_context']\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "path", [str(tmp_path)] + sys.path)
    result = run_live_operation_acceptance(
        module_name="real_operation_adapter", engineering_root=tmp_path
    )
    assert result["status"] == "PASS"
    import real_operation_adapter
    assert real_operation_adapter.calls == [True]
