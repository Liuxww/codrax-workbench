from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, Mapping


def attach_solution_portfolio(
    report_data: Mapping[str, Any], portfolio: Mapping[str, Any]
) -> Dict[str, Any]:
    """Attach PerfSage solutions without changing existing report calculations."""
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
    result["solutions"] = slots
    result["overview"]["optimization_solutions"] = slots["overview"]
    result["solution_status"] = portfolio.get("status", "NEED_MORE_EVIDENCE")
    result["solution_summary"] = portfolio.get("summary", "")
    result["solution_warnings"] = list(portfolio.get("warnings", []))
    return result


def _solution_card(solution: Mapping[str, Any]) -> Dict[str, Any]:
    estimate = solution.get("estimated_result") or {}
    evidence = solution.get("evidence_summary") or {}
    return {
        "solution_id": solution.get("solution_id", ""),
        "rank": solution.get("rank"),
        "title": solution.get("title", ""),
        "mechanism": solution.get("mechanism", ""),
        "root_causes": list(evidence.get("root_causes", [])),
        "affected_frames": evidence.get("affected_frames", 0),
        "priority_score": solution.get("priority_score", 0),
        "target": dict(solution.get("target") or {}),
        "actions": list(solution.get("actions", [])),
        "optimizable_ms": dict(estimate.get("optimizable_ms") or {}),
        "fully_solved_frames": dict(estimate.get("fully_solved_frames") or {}),
        "risk_level": solution.get("risk_level", "unknown"),
        "risks": list(solution.get("risks", [])),
        "validation": list(solution.get("validation", [])),
        "missing_code_context": list(solution.get("missing_code_context", [])),
        "source_refs": list(solution.get("source_refs", [])),
    }
