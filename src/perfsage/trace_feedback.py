"""Bounded Trace fact acquisition and immutable decision re-evaluation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError
from dataclasses import replace
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from .expert_playbooks import evaluate_expert_playbook
from .frame_data import CauseAggregate
from .trace_context import (
    TraceContextProvider,
    TraceQuery,
    TraceQueryResult,
    execute_deduplicated_batch,
)
from .trace_query_planner import TraceQueryPlanner


_FACT_TARGETS = {
    "function_aggregate": "frame_func_info",
    "io_file": "io_files",
    "blocking_threads": "blocking_threads",
    "binder_calls": "binder_calls",
    "thread_scheduling": "top_cpu_competitors",
    "render_stage": "phase_names",
}


def enrich_trace_facts(
    candidates: Sequence[CauseAggregate],
    provider: TraceContextProvider | None,
    *,
    planner: TraceQueryPlanner | None = None,
    baseline_by_frame: Mapping[str, Mapping] | None = None,
    timeout_seconds: float = 30.0,
    max_result_rows: int = 200,
) -> Tuple[List[CauseAggregate], Dict[str, Any]]:
    """Run at most one provider round and return new candidates plus audit data."""
    original = list(candidates)
    metadata: Dict[str, Any] = {
        "enabled": provider is not None,
        "query_count": 0,
        "status_counts": {},
        "decision_changes": [],
        "overlays": {},
    }
    if provider is None or not original:
        return original, metadata
    try:
        capabilities = list(provider.capabilities())
    except Exception as exc:
        metadata.update({"provider_error": type(exc).__name__, "provider_message": str(exc)})
        return original, metadata
    queries = (planner or TraceQueryPlanner()).plan(
        original, capabilities=capabilities, baseline_by_frame=baseline_by_frame,
    )
    metadata["query_count"] = len(queries)
    metadata["capabilities"] = capabilities
    metadata["queries"] = [_query_audit(item) for item in queries]
    if not queries:
        return original, metadata
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="perfsage-trace")
    future = executor.submit(execute_deduplicated_batch, provider, queries)
    try:
        results = future.result(timeout=timeout_seconds)
    except TimeoutError:
        future.cancel()
        results = [TraceQueryResult(item.query_id, "error", error_code="provider_timeout") for item in queries]
    except Exception as exc:
        results = [TraceQueryResult(
            item.query_id, "error", error_code="provider_exception", message=str(exc)
        ) for item in queries]
    finally:
        # Python 3.8 has no cancel_futures parameter; the provider contract is
        # still bounded by the caller-visible timeout and late output is ignored.
        executor.shutdown(wait=False)

    by_query = {query.query_id: query for query in queries}
    candidate_by_ref = {
        (item.frame_key, item.root_cause_id): item for item in original
    }
    contexts = {
        key: dict(item.context_summary) for key, item in candidate_by_ref.items()
    }
    outcomes: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for result in results:
        query = by_query.get(result.query_id)
        if query is None:
            continue
        result, status, error_code = _validated_result(result, max_result_rows)
        ref = _query_ref(result.query_id, candidate_by_ref)
        if ref is None:
            continue
        metadata["status_counts"][status] = metadata["status_counts"].get(status, 0) + 1
        outcome = {
            "query_id": result.query_id,
            "fact_type": query.fact_type,
            "side": query.side,
            "status": status,
            "error_code": error_code or result.error_code,
            "message": result.message,
            "coverage": dict(result.coverage),
            "source": dict(result.source),
        }
        outcomes.setdefault(ref, []).append(outcome)
        context = contexts[ref]
        context.setdefault("trace_query_outcomes", []).append(outcome)
        if status == "available":
            _merge_available(context, query, result)
        elif status == "empty" and result.coverage.get("complete") is True:
            context.setdefault("trace_confirmed_empty", []).append(query.fact_type)

    enriched: List[CauseAggregate] = []
    for item in original:
        ref = (item.frame_key, item.root_cause_id)
        context = contexts[ref]
        updated = replace(item, context_summary=context)
        enriched.append(updated)
        if ref not in outcomes:
            continue
        before = _decision_identity(item)
        after = _decision_identity(updated)
        if before != after:
            metadata["decision_changes"].append({
                "frame_key": item.frame_key,
                "root_cause_id": item.root_cause_id,
                "before": before,
                "after": after,
            })
        metadata["overlays"][_ref_key(*ref)] = context
    return enriched, metadata


def _validated_result(
    result: TraceQueryResult, max_result_rows: int
) -> Tuple[TraceQueryResult, str, str]:
    if result.status == "available":
        if len(result.facts) > max_result_rows:
            result = replace(
                result,
                facts=list(result.facts[:max_result_rows]),
                coverage={**dict(result.coverage), "complete": False, "truncated": True},
            )
        if not all(isinstance(row, Mapping) for row in result.facts):
            return result, "error", "invalid_fact_row"
        for row in result.facts:
            for key, value in row.items():
                if key.endswith(("_ms", "_time", "_cost")) and value is not None:
                    try:
                        if float(value) < 0:
                            return result, "error", "invalid_negative_duration"
                    except (TypeError, ValueError):
                        return result, "error", "invalid_numeric_fact"
    if result.status == "empty" and result.coverage.get("complete") is not True:
        return result, "error", "incomplete_empty_result"
    return result, result.status, ""


def _merge_available(context: Dict[str, Any], query: TraceQuery, result: TraceQueryResult) -> None:
    if query.side == "baseline":
        baseline_context = context.setdefault("comparison_baseline_context", {})
        _merge_available_into(baseline_context, query, result)
        return
    _merge_available_into(context, query, result)


def _merge_available_into(context: Dict[str, Any], query: TraceQuery, result: TraceQueryResult) -> None:
    rows = [dict(row) for row in result.facts]
    target = _FACT_TARGETS.get(query.fact_type, query.fact_type)
    previous = context.get(target)
    if previous not in (None, "", [], {}) and _has_direct_conflict(target, previous, rows):
        context.setdefault("trace_fact_conflicts", []).append({
            "fact_type": query.fact_type, "previous": previous, "queried": rows,
        })
        context["trace_fact_conflict"] = True
        return
    context[target] = rows
    context.setdefault("trace_fact_provenance", {})[query.fact_type] = {
        "query_id": query.query_id,
        "side": query.side,
        "coverage": dict(result.coverage),
        "source": dict(result.source),
    }
    if query.fact_type == "function_aggregate":
        context["frame_function_names"] = _names(rows, "function_name")
    elif query.fact_type == "io_file":
        rows.sort(key=lambda item: -_number(item.get("count")))
        context["io_top_file"] = rows[0] if rows else None
    elif query.fact_type == "blocking_threads":
        rows.sort(key=lambda item: -_number(item.get("cost")))
        context["top_blocking_thread"] = rows[0] if rows else None
    elif query.fact_type == "thread_scheduling":
        context["top_cpu_competitors"] = rows[:5]
    elif query.fact_type == "render_stage":
        context["phase_names"] = [
            str(row.get("phase_name")) for row in rows if row.get("phase_name")
        ]


def _has_direct_conflict(target: str, previous: Any, rows: Sequence[Mapping[str, Any]]) -> bool:
    if not isinstance(previous, list):
        return False
    identity = {"frame_func_info": "function_name", "io_files": "path", "blocking_threads": "thread_name"}.get(target)
    if not identity:
        return False
    old = {str(row.get(identity)): row for row in previous if isinstance(row, Mapping) and row.get(identity)}
    for row in rows:
        prior = old.get(str(row.get(identity)))
        if prior and any(
            key in prior and key in row and prior[key] != row[key]
            for key in set(prior) & set(row) - {identity}
        ):
            return True
    return False


def _decision_identity(candidate: CauseAggregate) -> Dict[str, Any]:
    decision = evaluate_expert_playbook(
        candidate.category, candidate.context_summary, candidate.sample_evidence,
        cause_name=candidate.cause_name, sources=candidate.sources,
    )
    intervention = decision.get("mechanism_intervention") or {}
    return {
        "branch_id": decision.get("branch_id"),
        "recommendation_mode": decision.get("recommendation_mode"),
        "intervention_id": intervention.get("intervention_id"),
        "intervention_mode": intervention.get("mode"),
    }


def _query_ref(query_id: str, candidates: Mapping[Tuple[str, str], CauseAggregate]):
    for ref in candidates:
        prefix = "%s:%s:" % ref
        if query_id.startswith(prefix):
            return ref
    return None


def _query_audit(query: TraceQuery) -> Dict[str, Any]:
    return {
        "query_id": query.query_id, "frame_key": dict(query.frame_key),
        "fact_type": query.fact_type, "operation": query.operation,
        "side": query.side, "parameters": dict(query.parameters),
    }


def _ref_key(frame_key: str, root_cause_id: str) -> str:
    return frame_key + "||" + root_cause_id


def _names(rows: Sequence[Mapping[str, Any]], key: str) -> List[str]:
    return [str(row.get(key)) for row in rows if row.get(key)][:20]


def _number(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
