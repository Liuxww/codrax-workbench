from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, Mapping
import logging
import json


LOGGER = logging.getLogger("perfsage.pipeline")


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
    for solution in portfolio.get("solutions", []):
        scope = solution.get("scope") or {}
        level = scope.get("level", "frame")
        key = scope.get("key", "")
        card = _solution_card(solution)
        if level == "overview":
            slots["overview"].append(card)
        elif level in slots:
            slots[level].setdefault(key, []).append(card)
        evidence = solution.get("evidence_summary") or {}
        estimate = solution.get("estimated_result") or {}
        per_frame_gain = estimate.get("per_frame_optimizable_ms") or {}
        for frame_key in evidence.get("affected_frame_keys", []):
            projected = _solution_card(solution)
            if frame_key in per_frame_gain:
                projected["optimizable_ms"] = dict(per_frame_gain[frame_key])
            _append_unique(slots["frame"].setdefault(frame_key, []), projected)
    slots["overview"].sort(key=_affected_frames, reverse=True)
    for level in ("app", "test_scene", "atom_operation", "frame"):
        for cards in slots[level].values():
            cards.sort(key=_affected_frames, reverse=True)
    for frame_key, cards in slots["frame"].items():
        slots["frame"][frame_key] = cards[:1]
    result["solutions"] = slots
    result["overview"]["optimization_solutions"] = slots["overview"]
    result["solution_status"] = portfolio.get("status", "NEED_MORE_EVIDENCE")
    result["solution_summary"] = portfolio.get("summary", "")
    result["solution_warnings"] = list(portfolio.get("warnings", []))
    LOGGER.info(json.dumps({
        "stage": "report_merge", "status": "completed",
        "overview_solution_count": len(slots["overview"]),
        "frame_solution_count": len(slots["frame"]),
        "app_scope_count": len(slots["app"]),
        "test_scene_scope_count": len(slots["test_scene"]),
        "atom_operation_scope_count": len(slots["atom_operation"]),
    }, ensure_ascii=False, sort_keys=True))
    return result


def _solution_card(solution: Mapping[str, Any]) -> Dict[str, Any]:
    estimate = solution.get("estimated_result") or {}
    evidence = solution.get("evidence_summary") or {}
    return {
        "solution_id": solution.get("solution_id", ""),
        "solution_fingerprint": solution.get("solution_fingerprint", ""),
        "recommendation_status": solution.get("recommendation_status", "conditional"),
        "recommendation_level": solution.get("recommendation_level", "mechanism"),
        "primary_root_cause_id": solution.get("primary_root_cause_id", ""),
        "supporting_root_cause_ids": list(solution.get("supporting_root_cause_ids", [])),
        "primary_domain": solution.get("primary_domain", "android"),
        "resource_effects": dict(solution.get("resource_effects") or {}),
        "conflict_tags": list(solution.get("conflict_tags", [])),
        "generation_source": solution.get("generation_source", "model"),
        "root_cause_refs": list(solution.get("root_cause_refs", [])),
        "rank": solution.get("rank"),
        "title": solution.get("title", ""),
        "mechanism": solution.get("mechanism", ""),
        "root_causes": list(evidence.get("root_causes", [])),
        "affected_frames": evidence.get("affected_frames", 0),
        "target": dict(solution.get("target") or {}),
        "actions": list(solution.get("actions", [])),
        "optimizable_ms": dict(estimate.get("optimizable_ms") or {}),
        "fully_solved_frames": dict(estimate.get("fully_solved_frames") or {}),
        "risk_level": solution.get("risk_level", "unknown"),
        "risks": list(solution.get("risks", [])),
        "validation": list(solution.get("validation", [])),
        "missing_code_context": list(solution.get("missing_code_context", [])),
        "source_refs": list(solution.get("source_refs", [])),
        "code_changes": list(solution.get("code_changes", [])),
        "reference_materials": list(solution.get("reference_materials", [])),
    }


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
