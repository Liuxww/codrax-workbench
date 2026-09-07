"""Live adapter boundary checks; never a certificate of database provenance."""
from __future__ import annotations

import hashlib
import importlib
import inspect
import json
from pathlib import Path
from typing import Any, Mapping

from .contract_validation import validate_perfsage_context
from .frame_data import FrameDataAdapter


class LiveAcceptanceError(ValueError):
    """Only non-sensitive error codes/field locations belong in this exception."""


def _require(condition, code):
    if not condition:
        raise LiveAcceptanceError(code)


def _index(envelope, analysis_id):
    _require(isinstance(envelope, Mapping), "ENVELOPE_REQUIRED")
    _require(set(envelope) == {"analysis_id", "contexts"}, "ENVELOPE_FIELDS_INVALID")
    _require(envelope["analysis_id"] == analysis_id, "ANALYSIS_ID_MISMATCH")
    contexts = envelope["contexts"]
    _require(isinstance(contexts, list) and bool(contexts), "REAL_SAMPLE_EMPTY")
    indexed = {}
    for position, context in enumerate(contexts):
        _require(isinstance(context, Mapping), "CONTEXT_REQUIRED:%d" % position)
        _require(context.get("schema_version") == "2.1", "SCHEMA_VERSION_REQUIRED:%d" % position)
        _require(context.get("analysis_id") == analysis_id, "CONTEXT_ANALYSIS_MISMATCH:%d" % position)
        try:
            validate_perfsage_context(context)
        except Exception:
            # Schema errors can contain internal values: do not export them.
            raise LiveAcceptanceError("CONTEXT_INVALID:%d" % position) from None
        key = context["frame_key"]
        identity = (str(key["trace_path_id"]), str(key["function_name"]))
        _require(identity not in indexed, "DUPLICATE_FRAME:%d" % position)
        indexed[identity] = context
    return indexed


def verify_live_payload(actual, expected, *, analysis_id):
    """Compare all fields, independent of frame ordering, then consume via PerfSage."""
    wanted = _index(expected, analysis_id)
    received = _index(actual, analysis_id)
    _require(set(wanted) == set(received), "FRAME_SET_MISMATCH")
    for position, key in enumerate(wanted):
        _require(wanted[key] == received[key], "FRAME_CONTENT_MISMATCH:%d" % position)
    try:
        analysis = FrameDataAdapter().build([
            {"perfsage_context": context} for context in received.values()
        ])
    except Exception:
        raise LiveAcceptanceError("PERFSAGE_CONSUMPTION_FAILED") from None
    _require(len(analysis.frames) == len(received), "CONSUMED_FRAME_COUNT_MISMATCH")
    return {"status": "PASS", "stage": "live_frame_contract",
            "received_frames": len(received), "consumed_frames": len(analysis.frames),
            "scope": "adapter_boundary_only", "provenance_requires_human_review": True}


def run_live_acceptance(*, module_name, engineering_root, snapshot_path, approved_sha256):
    """Import and invoke the real adapter, not an agent-written PASS artifact.

    snapshot hash must be approved independently BEFORE the adapter is executed.
    The CLI never reads model settings or invokes a network model.
    """
    raw = Path(snapshot_path).read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == approved_sha256.lower(), "SNAPSHOT_HASH_MISMATCH")
    try:
        expected = json.loads(raw)
        analysis_id = expected["analysis_id"]
        _index(expected, analysis_id)
    except LiveAcceptanceError:
        raise
    except Exception:
        raise LiveAcceptanceError("SNAPSHOT_INVALID") from None
    try:
        module = importlib.import_module(module_name)
        provider = getattr(module, "fetch_frame_contexts")
        source = Path(inspect.getsourcefile(provider)).resolve()
        source.relative_to(Path(engineering_root).resolve())
    except Exception:
        raise LiveAcceptanceError("PROVIDER_NOT_IN_ENGINEERING") from None
    parameters = list(inspect.signature(provider).parameters.values())
    _require(len(parameters) == 1 and parameters[0].name == "request"
             and parameters[0].kind == inspect.Parameter.KEYWORD_ONLY
             and parameters[0].default is inspect.Parameter.empty,
             "PROVIDER_SIGNATURE_MISMATCH")
    _require(not inspect.iscoroutinefunction(provider), "SYNC_PROVIDER_REQUIRED")
    try:
        actual = provider(request={"analysis_id": analysis_id})
    except Exception:
        raise LiveAcceptanceError("PROVIDER_CALL_FAILED") from None
    result = verify_live_payload(actual, expected, analysis_id=analysis_id)
    result["provider_source_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    return result
