"""Live operation-context gate; consumes current in-memory production data only."""
from __future__ import annotations

import hashlib
import importlib
import inspect
from pathlib import Path
from typing import Any, Mapping

from .operation_pattern_mining import OperationContractError, OperationPatternMiner
from .operation_batching import OperationBatchProviderError, analyze_operation_batches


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
    """Invoke the preferred batch provider, with legacy full-context fallback."""
    try:
        module = importlib.import_module(module_name)
        factory = getattr(module, "create_operation_context_provider", None)
        legacy = getattr(module, "fetch_operation_context", None)
        entry = factory if callable(factory) else legacy
        _require(callable(entry), "PROVIDER_ENTRY_NOT_FOUND")
        source = Path(inspect.getsourcefile(entry)).resolve()
        source.relative_to(Path(engineering_root).resolve())
    except Exception:
        raise LiveOperationAcceptanceError("PROVIDER_NOT_IN_ENGINEERING") from None
    _require(not inspect.signature(entry).parameters, "PROVIDER_SIGNATURE_MISMATCH")
    _require(not inspect.iscoroutinefunction(entry), "SYNC_PROVIDER_REQUIRED")
    try:
        supplied = entry()
    except Exception:
        raise LiveOperationAcceptanceError("PROVIDER_CALL_FAILED") from None
    if callable(factory):
        try:
            artifacts = analyze_operation_batches(supplied)
        except (OperationBatchProviderError, OperationContractError) as exc:
            code = getattr(exc, "reason_code", None) or str(exc)
            raise LiveOperationAcceptanceError(code) from None
        operation_result = artifacts["operation_mining_result"]
        result = {
            "status": "PASS", "stage": "live_operation_batch_contract",
            "source_counts": artifacts["source_counts"],
            "batch_count": artifacts["batch_count"],
            "max_batch_counts": artifacts["max_batch_counts"],
            "operation_pair_count": len(operation_result.get("operation_pair_summaries", [])),
            "insight_count": len(operation_result.get("canonical_insights", [])),
            "solution_count": len(operation_result.get("canonical_solutions", [])),
            "scope": "adapter_boundary_only", "provenance_requires_human_review": True,
        }
    else:
        result = dict(verify_live_operation_context(supplied))
    result["provider_source_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    return result
