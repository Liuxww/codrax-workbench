"""Live operation-context gate; consumes current in-memory production data only."""
from __future__ import annotations

import hashlib
import importlib
import inspect
from pathlib import Path
from typing import Any, Mapping

from .operation_pattern_mining import OperationContractError, OperationPatternMiner


class LiveOperationAcceptanceError(ValueError):
    """Contains only stable, non-sensitive acceptance codes."""


def _require(condition: bool, code: str) -> None:
    if not condition:
        raise LiveOperationAcceptanceError(code)


def _records(value: Any):
    if hasattr(value, "to_dict"):
        return value.to_dict("records")
    return list(value or [])


def verify_live_operation_context(operation_context: Mapping[str, Any]) -> Mapping[str, Any]:
    """Validate, consume and reconcile real operation data without persistence."""
    _require(isinstance(operation_context, Mapping), "OPERATION_CONTEXT_REQUIRED")
    try:
        result = OperationPatternMiner().analyze(operation_context)
    except OperationContractError as exc:
        # The detailed safe diagnostic is already emitted by the miner.
        raise LiveOperationAcceptanceError(exc.reason_code) from None
    except Exception:
        raise LiveOperationAcceptanceError("OPERATION_CONSUMPTION_FAILED") from None

    counts = {}
    for side in ("target", "baseline"):
        source = operation_context.get(side) or {}
        jank_rows = _records(source.get("jank_frames"))
        jank_keys = {
            (str(row.get("trace_path_id")), str(row.get("function_name")))
            for row in jank_rows
        }
        _require(len(jank_rows) == len(jank_keys), "%s_JANK_KEYS_NOT_UNIQUE" % side.upper())
        consumed = sum(
            int((item.get(side) or {}).get("jank_count") or 0)
            for item in result.get("operation_pair_summaries") or []
        )
        _require(consumed == len(jank_keys), "%s_JANK_COUNT_MISMATCH" % side.upper())
        counts[side] = {
            "operations": len(_records(source.get("operations"))),
            "frames": len(_records(source.get("frames"))),
            "jank_frames": len(jank_keys),
            "events": len(_records(source.get("events"))),
            "trace_metadata": len(_records(source.get("trace_metadata"))),
        }

    return {
        "status": "PASS",
        "stage": "live_operation_contract",
        "source_counts": counts,
        "operation_pair_count": len(result.get("operation_pair_summaries") or []),
        "insight_count": len(result.get("canonical_insights") or []),
        "solution_count": len(result.get("canonical_solutions") or []),
        "scope": "adapter_boundary_only",
        "provenance_requires_human_review": True,
    }


def run_live_operation_acceptance(*, module_name: str, engineering_root: Path):
    """Invoke one zero-argument provider located inside the engineering tree."""
    try:
        module = importlib.import_module(module_name)
        provider = getattr(module, "fetch_operation_context")
        source = Path(inspect.getsourcefile(provider)).resolve()
        source.relative_to(Path(engineering_root).resolve())
    except Exception:
        raise LiveOperationAcceptanceError("PROVIDER_NOT_IN_ENGINEERING") from None
    _require(not inspect.signature(provider).parameters, "PROVIDER_SIGNATURE_MISMATCH")
    _require(not inspect.iscoroutinefunction(provider), "SYNC_PROVIDER_REQUIRED")
    try:
        payload = provider()
    except Exception:
        raise LiveOperationAcceptanceError("PROVIDER_CALL_FAILED") from None
    result = dict(verify_live_operation_context(payload))
    result["provider_source_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    return result
