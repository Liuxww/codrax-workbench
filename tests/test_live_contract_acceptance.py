import copy
import hashlib
import json
import sys
from pathlib import Path

import pytest

from perfsage.live_contract_acceptance import (
    LiveAcceptanceError, run_live_acceptance, verify_live_payload,
)


@pytest.fixture
def envelope():
    context = json.loads((Path(__file__).parents[1] /
        "examples/perfsage_context_internal.json").read_text(encoding="utf-8"))
    return {"analysis_id": context["analysis_id"], "contexts": [context]}


def test_consumes_contract(envelope):
    result = verify_live_payload(envelope, envelope, analysis_id=envelope["analysis_id"])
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
        verify_live_payload(actual, envelope, analysis_id=envelope["analysis_id"])


def test_invokes_provider_and_checks_signature(envelope, tmp_path, monkeypatch):
    # Synthetic unit test ONLY. This does not count as intranet acceptance.
    snapshot = tmp_path / "snapshot.json"
    snapshot.write_text(json.dumps(envelope), encoding="utf-8")
    digest = hashlib.sha256(snapshot.read_bytes()).hexdigest()
    module = tmp_path / "unit_live_provider.py"
    module.write_text("calls = []\ndef fetch_frame_contexts(*, request):\n"
                      "    calls.append(request)\n    return " + repr(envelope), encoding="utf-8")
    monkeypatch.setattr(sys, "path", [str(tmp_path)] + sys.path)
    args = dict(module_name="unit_live_provider", engineering_root=tmp_path,
                snapshot_path=snapshot, approved_sha256=digest)
    assert run_live_acceptance(**args)["status"] == "PASS"
    import unit_live_provider
    assert unit_live_provider.calls == [{"analysis_id": envelope["analysis_id"]}]
    with pytest.raises(LiveAcceptanceError, match="SNAPSHOT_HASH_MISMATCH"):
        run_live_acceptance(**dict(args, approved_sha256="0" * 64))
    def wrong(data):
        return envelope
    monkeypatch.setattr(unit_live_provider, "fetch_frame_contexts", wrong)
    with pytest.raises(LiveAcceptanceError):
        run_live_acceptance(**args)
