import copy
import hashlib
import json
import sys
import logging
from pathlib import Path

import pytest

from perfsage.live_contract_acceptance import (
    LiveAcceptanceError, run_live_acceptance, verify_live_payload,
)


@pytest.fixture
def envelope():
    context = json.loads((Path(__file__).parents[1] /
        "examples/perfsage_context_internal.json").read_text(encoding="utf-8"))
    context.pop("analysis_id", None)
    return {"contexts": [context]}


def test_consumes_contract(envelope):
    result = verify_live_payload(envelope, envelope)
    assert result["consumed_frames"] == 1
    assert result["scope"] == "adapter_boundary_only"


@pytest.mark.parametrize("fault,code", [
    ("empty", "REAL_SAMPLE_EMPTY"),
    ("duplicate", "DUPLICATE_FRAME"),
    ("schema", "SCHEMA_VERSION_REQUIRED"),
    ("evidence", "FRAME_CONTENT_MISMATCH"),
    ("missing", "CONTEXT_INVALID"),
])
def test_rejects_missing_or_changed_data(envelope, fault, code):
    actual = copy.deepcopy(envelope)
    if fault == "empty":
        actual["contexts"] = []
    elif fault == "duplicate":
        actual["contexts"] *= 2
    elif fault == "schema":
        actual["contexts"][0]["schema_version"] = "unknown"
    elif fault == "evidence":
        actual["contexts"][0]["root_causes"][0]["evidence"] = "changed"
    else:
        del actual["contexts"][0]["frame_key"]
    with pytest.raises(LiveAcceptanceError, match=code):
        verify_live_payload(actual, envelope)


def test_invokes_provider_and_checks_signature(envelope, tmp_path, monkeypatch):
    # Synthetic unit test ONLY. This does not count as intranet acceptance.
    module = tmp_path / "unit_live_provider.py"
    module.write_text("calls = []\ndef fetch_frame_contexts():\n"
                      "    calls.append(True)\n    return " + repr(envelope), encoding="utf-8")
    monkeypatch.setattr(sys, "path", [str(tmp_path)] + sys.path)
    args = dict(module_name="unit_live_provider", engineering_root=tmp_path)
    assert run_live_acceptance(**args)["status"] == "PASS"
    import unit_live_provider
    assert unit_live_provider.calls == [True]
    def wrong(data):
        return envelope
    monkeypatch.setattr(unit_live_provider, "fetch_frame_contexts", wrong)
    with pytest.raises(LiveAcceptanceError):
        run_live_acceptance(**args)

def test_memory_only_gate_does_not_claim_source_comparison(envelope):
    result = verify_live_payload(envelope)
    assert result["status"] == "PASS"
    assert result["source_comparison_performed"] is False


def test_live_gate_schema_version_failure_is_actionable(envelope, caplog):
    envelope["contexts"][0]["schema_version"] = "2.0"
    logger = logging.getLogger("perfsage.pipeline")
    logger.addHandler(caplog.handler)
    try:
        with pytest.raises(LiveAcceptanceError, match="SCHEMA_VERSION_REQUIRED:0"):
            verify_live_payload(envelope)
    finally:
        logger.removeHandler(caplog.handler)
    events = [json.loads(record.getMessage()) for record in caplog.records]
    event = next(item for item in events if item.get("json_path") == "$.schema_version")
    assert event["rule_code"] == "CONST_MISMATCH"
    assert event["expected"] == "2.1"
    assert "设置为契约要求值" in event["remediation"]


def test_consumption_failure_logs_conflicting_positions_without_values(envelope, caplog):
    other = copy.deepcopy(envelope["contexts"][0])
    other["frame_key"]["function_name"] = "private-frame-identity"
    other["root_causes"][0]["perfsage_category"] = "lock_contention"
    envelope["contexts"].append(other)
    logger = logging.getLogger("perfsage.pipeline")
    logger.addHandler(caplog.handler)
    try:
        with pytest.raises(LiveAcceptanceError, match="PERFSAGE_CONSUMPTION_FAILED"):
            verify_live_payload(envelope)
    finally:
        logger.removeHandler(caplog.handler)
    events = [json.loads(record.getMessage()) for record in caplog.records]
    conflict = next(event for event in events if event.get("rule_code") == "ROOT_CAUSE_CATEGORY_CONFLICT")
    assert conflict["context_number"] == 2
    assert conflict["related_context_number"] == 1
    assert conflict["json_path"] == "$.root_causes[0].perfsage_category"
    summary = next(event for event in events if event.get("reason_code") == "PERFSAGE_CONSUMPTION_FAILED")
    assert summary["exception_type"] == "FrameDataError"
    assert any(item["module"] == "frame_data.py" for item in summary["code_locations"])
    assert "private-frame-identity" not in caplog.text
    assert other["root_causes"][0]["root_cause_id"] not in caplog.text


def test_unexpected_consumption_error_keeps_message_private(envelope, monkeypatch, caplog):
    from perfsage.frame_data import FrameDataAdapter
    def broken(*args, **kwargs):
        raise RuntimeError("secret source text")
    monkeypatch.setattr(FrameDataAdapter, "build", broken)
    logger = logging.getLogger("perfsage.pipeline")
    logger.addHandler(caplog.handler)
    try:
        with pytest.raises(LiveAcceptanceError, match="PERFSAGE_CONSUMPTION_FAILED"):
            verify_live_payload(envelope)
    finally:
        logger.removeHandler(caplog.handler)
    assert '"exception_type": "RuntimeError"' in caplog.text
    assert "secret source text" not in caplog.text


def test_consumption_duplicate_log_identifies_both_positions(envelope, caplog):
    contexts = [copy.deepcopy(envelope["contexts"][0]) for _ in range(2)]
    logger = logging.getLogger("perfsage.pipeline")
    logger.addHandler(caplog.handler)
    try:
        from perfsage.live_contract_acceptance import _log_consumption_failure
        _log_consumption_failure(ValueError("private-value"), contexts)
    finally:
        logger.removeHandler(caplog.handler)
    events = [json.loads(record.getMessage()) for record in caplog.records]
    event = next(item for item in events if item.get("rule_code") == "DUPLICATE_FRAME_KEY")
    assert event["context_number"] == 2
    assert event["related_context_number"] == 1
    assert event["json_path"] == "$.frame_key"
    assert "private-value" not in caplog.text
