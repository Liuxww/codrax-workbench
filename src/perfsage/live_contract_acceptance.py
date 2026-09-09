"""Live adapter boundary checks; never a certificate of database provenance."""
from __future__ import annotations

import hashlib
import importlib
import inspect
from pathlib import Path
from typing import Any, Mapping

from .contract_validation import validate_perfsage_context
from .frame_data import FrameDataAdapter


class LiveAcceptanceError(ValueError):
    """Only non-sensitive error codes/field locations belong in this exception."""


def _require(condition, code):
    if not condition:
        raise LiveAcceptanceError(code)


def _index(envelope):
    _require(isinstance(envelope, Mapping), "ENVELOPE_REQUIRED")
    _require(set(envelope) == {"contexts"}, "ENVELOPE_FIELDS_INVALID")
    contexts = envelope["contexts"]
    _require(isinstance(contexts, list) and bool(contexts), "REAL_SAMPLE_EMPTY")
    indexed = {}
    for position, context in enumerate(contexts):
        _require(isinstance(context, Mapping), "CONTEXT_REQUIRED:%d" % position)
        _require(context.get("schema_version") == "2.1", "SCHEMA_VERSION_REQUIRED:%d" % position)
        try:
            validate_perfsage_context(context, context_index=position)
        except Exception:
            # Schema errors can contain internal values: do not export them.
            raise LiveAcceptanceError("CONTEXT_INVALID:%d" % position) from None
        key = context["frame_key"]
        identity = (str(key["trace_path_id"]), str(key["function_name"]))
        _require(identity not in indexed, "DUPLICATE_FRAME:%d" % position)
        indexed[identity] = context
    return indexed


def verify_live_payload(actual, expected=None):
    """Compare all fields, independent of frame ordering, then consume via PerfSage."""
    received = _index(actual)
    if expected is not None:
        wanted = _index(expected)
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
            "scope": "adapter_boundary_only", "source_comparison_performed": expected is not None, "provenance_requires_human_review": True}


def run_live_acceptance(*, module_name, engineering_root):
    """Invoke a current-run adapter. No snapshot, task ID, storage or model."""
    try:
        module = importlib.import_module(module_name)
        provider = getattr(module, "fetch_frame_contexts")
        source = Path(inspect.getsourcefile(provider)).resolve()
        source.relative_to(Path(engineering_root).resolve())
    except Exception:
        raise LiveAcceptanceError("PROVIDER_NOT_IN_ENGINEERING") from None
    parameters = list(inspect.signature(provider).parameters.values())
    _require(not parameters, "PROVIDER_SIGNATURE_MISMATCH")
    _require(not inspect.iscoroutinefunction(provider), "SYNC_PROVIDER_REQUIRED")
    try:
        actual = provider()
    except Exception:
        raise LiveAcceptanceError("PROVIDER_CALL_FAILED") from None
    result = verify_live_payload(actual)
    result["provider_source_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    return result
