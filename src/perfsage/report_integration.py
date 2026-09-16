from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import hashlib
from typing import Any, Dict, Mapping
import logging
import json
import math


LOGGER = logging.getLogger("perfsage.pipeline")


_CATEGORY_OWNER_DOMAINS = {
    "cpu_scheduling_delay": "调度性能",
    "priority_inversion": "调度性能",
    "compute_supply_shortage": "调度性能",
    "io_blocking": "IO / 存储",
    "sleep_blocking": "线程同步",
    "lock_contention": "线程同步",
    "binder_blocking": "Binder / IPC",
    "high_load": "业务负载",
    "gc": "内存 / GC",
    "jit_compilation": "运行时 / JIT",
    "shader_compilation": "图形 / Shader",
    "gpu_long_task": "图形 / GPU",
}


def build_issue_list_from_frames(analysis: Any) -> list:
    """Build actionable issue rows from normalized frame facts.

    One frame contributes at most once to the same root cause. Different root
    causes on the same frame remain independent, matching aggregate_causes().
    """
    grouped: Dict[tuple, Dict[str, Any]] = {}
    for frame in analysis.frames:
        causes_by_id = {}
        for cause in frame.causes:
            if not cause.actionable:
                continue
            existing = causes_by_id.get(cause.root_cause_id)
            if existing is None or cause.rank < existing.rank:
                causes_by_id[cause.root_cause_id] = cause
        for cause in causes_by_id.values():
            key = (
                frame.app_name, frame.test_scene_name, frame.atom_scene_operation,
                cause.root_cause_id, cause.name, cause.category,
            )
            item = grouped.setdefault(key, {
                "app_name": frame.app_name,
                "test_scene_name": frame.test_scene_name,
                "atom_scene_operation": frame.atom_scene_operation,
                "root_cause": cause.name,
                "root_cause_id": cause.root_cause_id,
                "perfsage_category": cause.category,
                "owner_domain": _CATEGORY_OWNER_DOMAINS.get(cause.category, "待确认"),
                "frame_keys": [],
                "evidence": [],
            })
            item["frame_keys"].append(frame.frame_key)
            if cause.evidence and cause.evidence not in item["evidence"]:
                item["evidence"].append(cause.evidence)

    total_frames = max(1, int(analysis.frame_count))
    issues = []
    for key, item in grouped.items():
        frame_keys = item.pop("frame_keys")
        evidence = item.pop("evidence")
        digest = hashlib.sha1("\x1f".join(str(value) for value in key).encode("utf-8")).hexdigest()[:12]
        issues.append({
            "issue_id": "issue_" + digest,
            **item,
            "affected_frames": len(frame_keys),
            "total_frame_ratio": round(len(frame_keys) / total_frames * 100, 1),
            "representative_frame_keys": frame_keys[:3],
            "evidence_summary": "；".join(evidence[:2]) or "已由最终根因确认，暂无补充证据文本。",
        })
    issues.sort(key=lambda item: (-item["affected_frames"], item["app_name"], item["test_scene_name"], item["root_cause_id"]))
    LOGGER.info(json.dumps({
        "stage": "issue_list_build", "status": "completed",
        "issue_count": len(issues), "source_frame_count": int(analysis.frame_count),
    }, ensure_ascii=False, sort_keys=True))
    return issues


def attach_solution_portfolio(
    report_data: Mapping[str, Any], portfolio: Mapping[str, Any]
) -> Dict[str, Any]:
    """Attach PerfSage solutions without changing existing report calculations."""
    LOGGER.info(json.dumps({
        "stage": "report_merge", "status": "started",
        "portfolio_solution_count": len(portfolio.get("solutions", [])),
    }, ensure_ascii=False, sort_keys=True))
    result = deepcopy(dict(report_data))
    result.setdefault("overview", {})
    slots: Dict[str, Any] = {
        "overview": [],
        "app": {},
        "test_scene": {},
        "atom_operation": {},
        "frame": {},
    }
    frame_duration_by_key = {
        str(item.get("frame_key")): (item.get("target") or {}).get("frame_duration_ms")
        for item in (result.get("frame") or {}).get("items", [])
        if isinstance(item, Mapping) and item.get("frame_key")
    }
    overview_candidates = []
    for solution in portfolio.get("solutions", []):
        scope = solution.get("scope") or {}
        level = scope.get("level", "frame")
        key = scope.get("key", "")
        card = _solution_card(solution)
        if level == "overview":
            overview_candidates.append(card)
            selection = solution.get("report_selection")
            # Portfolios produced before evidence-aware selection remain
            # compatible. New portfolios expose only explicitly selected cards.
            if not isinstance(selection, Mapping) or selection.get("selected"):
                slots["overview"].append(card)
        elif level in slots:
            slots[level].setdefault(key, []).append(card)
        evidence = solution.get("evidence_summary") or {}
        estimate = solution.get("estimated_result") or {}
        per_frame_gain = estimate.get("per_frame_optimizable_ms") or {}
        for frame_key in evidence.get("affected_frame_keys", []):
            projected = _solution_card(solution)
            if frame_key in per_frame_gain:
                projected["optimizable_ms"] = _normalize_gain_range(
                    per_frame_gain[frame_key], frame_duration_by_key.get(str(frame_key))
                )
            _append_unique(slots["frame"].setdefault(frame_key, []), projected)
    slots["overview"].sort(key=_affected_frames, reverse=True)
    for level in ("app", "test_scene", "atom_operation", "frame"):
        for cards in slots[level].values():
            cards.sort(key=_affected_frames, reverse=True)
    for frame_key, cards in slots["frame"].items():
        slots["frame"][frame_key] = cards[:1]
    result["solutions"] = slots
    result["overview"]["optimization_solutions"] = slots["overview"]
    result["overview"]["root_cause_solution_candidates"] = overview_candidates
    selection_summary = dict(
        (portfolio.get("metadata") or {}).get("report_recommendation_selection") or {}
    )
    if not selection_summary:
        selection_summary = {
            "candidate_count": len(overview_candidates),
            "selected_count": len(slots["overview"]),
            "excluded_count": len(overview_candidates) - len(slots["overview"]),
        }
    result["overview"]["root_cause_solution_selection"] = selection_summary
    result["solution_status"] = portfolio.get("status", "NEED_MORE_EVIDENCE")
    result["solution_summary"] = portfolio.get("summary", "")
    result["solution_warnings"] = list(portfolio.get("warnings", []))
    LOGGER.info(json.dumps({
        "stage": "report_merge", "status": "completed",
        "overview_solution_count": len(slots["overview"]),
        "overview_candidate_count": len(overview_candidates),
        "frame_solution_count": len(slots["frame"]),
        "app_scope_count": len(slots["app"]),
        "test_scene_scope_count": len(slots["test_scene"]),
        "atom_operation_scope_count": len(slots["atom_operation"]),
    }, ensure_ascii=False, sort_keys=True))
    return result


def attach_operation_mining(report_data: Mapping[str, Any], operation_result: Mapping[str, Any]) -> Dict[str, Any]:
    """Attach operation-level output to the existing six-page offline template."""
    if operation_result.get("schema_version") != "operation_mining_result/0.1":
        raise ValueError("unsupported operation mining result")
    result = deepcopy(dict(report_data))
    result["operation_mining"] = {
        "canonical_insights": list(operation_result.get("canonical_insights", [])),
        "canonical_solutions": list(operation_result.get("canonical_solutions", [])),
        "operation_pair_summaries": list(operation_result.get("operation_pair_summaries", [])),
        # Scope-specific chart facts are computed by OperationPatternMiner from
        # raw frames/trials.  Keep them separate from conclusions so the offline
        # renderer never has to reconstruct statistics from display samples.
        "visual_evidence": dict(operation_result.get("visual_evidence", {})),
        "manifest": dict(operation_result.get("manifest", {})),
    }
    return result


def attach_progressive_diagnosis(
    report_data: Mapping[str, Any], progressive_result: Mapping[str, Any]
) -> Dict[str, Any]:
    """Attach the optional cross-frame sidecar without altering legacy slots."""
    if progressive_result.get("schema_version") not in {"progressive_cross_frame_result/0.1", "active_diagnosis_batch/0.1"}:
        raise ValueError("unsupported progressive cross-frame result")
    result = deepcopy(dict(report_data))
    result["progressive_diagnosis"] = {
        "mode": progressive_result.get("mode", "sidecar"),
        "summary": dict(progressive_result.get("summary", {})),
        "issue_cases": list(progressive_result.get("issue_cases", [])),
        "alignments": list(progressive_result.get("alignments", [])),
          "diagnostics": dict(progressive_result.get("diagnostics", {})),
          "analysis_trace": list(progressive_result.get("analysis_trace", [])),
          "history_observations": list(progressive_result.get("history_observations", [])),
      }
    if progressive_result.get("schema_version") == "active_diagnosis_batch/0.1":
        from .active_report_scopes import active_scope_views
        result["progressive_diagnosis"]["scope_views"] = active_scope_views(progressive_result)
    return result


def attach_cross_scope_mining(
    report_data: Mapping[str, Any],
    quality_result: Mapping[str, Any],
    insight_result: Mapping[str, Any],
    lenses_by_scope: Mapping[str, Mapping[str, Any]],
) -> Dict[str, Any]:
    """Attach deterministic system-level evidence without changing jank totals.

    Cross-scope insights are intentionally separate from the legacy solution
    portfolio: most start as a bounded OSS evidence request, not a completed
    code-change recommendation.
    """
    if insight_result.get("schema_version") != "cross_scope_insight_result/0.1":
        raise ValueError("unsupported cross-scope insight result")
    result = deepcopy(dict(report_data))
    insights = list(insight_result.get("insights", []))
    frame_insights: Dict[str, list] = {}
    for insight in insights:
        keys = insight.get("drilldown_keys") or {}
        trace_id, function_name = keys.get("trace_path_id"), keys.get("function_name")
        if trace_id and function_name:
            frame_insights.setdefault("%s::%s" % (trace_id, function_name), []).append(insight)
    result["cross_scope_mining"] = {
        "quality_gate": dict(quality_result),
        "insights": insights,
        "lenses_by_scope": {
            str(scope): list((bundle or {}).get("results", []))
            for scope, bundle in lenses_by_scope.items()
        },
        "frame_insights": frame_insights,
        "thresholds": dict(insight_result.get("thresholds", {})),
    }
    result.setdefault("overview", {})["cross_scope_summary"] = {
        "insight_count": len(insights),
        "quality_status": quality_result.get("overall_status", "not_evaluated"),
        "valid_trial_count": (quality_result.get("summary") or {}).get("valid", 0),
        "suspect_trial_count": (quality_result.get("summary") or {}).get("suspect", 0),
        "invalid_trial_count": (quality_result.get("summary") or {}).get("invalid", 0),
    }
    return result


def _solution_card(solution: Mapping[str, Any]) -> Dict[str, Any]:
    estimate = solution.get("estimated_result") or {}
    evidence = solution.get("evidence_summary") or {}
    return {
        "solution_id": solution.get("solution_id", ""),
        "solution_fingerprint": solution.get("solution_fingerprint", ""),
        "recommendation_status": solution.get("recommendation_status", "conditional"),
        "recommendation_mode": solution.get("recommendation_mode", "modify"),
        "recommendation_level": solution.get("recommendation_level", "mechanism"),
        "primary_root_cause_id": solution.get("primary_root_cause_id", ""),
        "supporting_root_cause_ids": list(solution.get("supporting_root_cause_ids", [])),
        "primary_domain": solution.get("primary_domain", "android"),
        "resource_effects": dict(solution.get("resource_effects") or {}),
        "conflict_tags": list(solution.get("conflict_tags", [])),
        "generation_source": solution.get("generation_source", "model"),
        "evidence_match": dict(solution.get("evidence_match") or {}),
        "recommendation_priority": dict(solution.get("recommendation_priority") or {}),
        "report_selection": dict(solution.get("report_selection") or {}),
        "evidence_identity": dict(solution.get("evidence_identity") or {}),
        "root_cause_refs": list(solution.get("root_cause_refs", [])),
        "rank": solution.get("rank"),
        "title": solution.get("title", ""),
        "root_causes": list(evidence.get("root_causes", [])),
        "affected_frames": evidence.get("affected_frames", 0),
        "target": dict(solution.get("target") or {}),
        "actions": list(solution.get("actions", [])),
        "optimizable_ms": _normalize_gain_range(estimate.get("optimizable_ms") or {}),
        "fully_solved_frames": dict(estimate.get("fully_solved_frames") or {}),
        "risk_level": solution.get("risk_level", "unknown"),
        "risks": list(solution.get("risks", [])),
        "validation": list(solution.get("validation", [])),
        "missing_code_context": list(solution.get("missing_code_context", [])),
        "source_refs": list(solution.get("source_refs", [])),
        "code_changes": list(solution.get("code_changes", [])),
        "code_ownership": dict(solution.get("code_ownership") or {}),
        "reference_materials": list(solution.get("reference_materials", [])),
        "research_inspirations": list(solution.get("research_inspirations", [])),
    }


def _normalize_gain_range(value: Any, cap: Any = None) -> Dict[str, float]:
    """Return a display-safe benefit interval without inventing an estimate."""
    if not isinstance(value, Mapping):
        return {}
    try:
        low = float(value.get("low"))
        high = float(value.get("high"))
    except (TypeError, ValueError):
        return {}
    if not math.isfinite(low) or not math.isfinite(high):
        return {}
    low, high = sorted((max(0.0, low), max(0.0, high)))
    if cap is not None:
        try:
            frame_cap = max(0.0, float(cap))
        except (TypeError, ValueError):
            frame_cap = None
        if frame_cap is not None and math.isfinite(frame_cap):
            low = min(low, frame_cap)
            high = min(high, frame_cap)
    if high <= 0:
        return {}
    return {"low": round(low, 3), "high": round(max(low, high), 3)}


def _affected_frames(card: Mapping[str, Any]) -> int:
    try:
        return int(card.get("affected_frames", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _append_unique(cards: list, card: Dict[str, Any]) -> None:
    solution_id = card.get("solution_id")
    if solution_id and any(item.get("solution_id") == solution_id for item in cards):
        return
    cards.append(card)
