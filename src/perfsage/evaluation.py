from __future__ import annotations

from typing import Any, Dict, Iterable, Mapping


def score_portfolio(portfolio: Mapping[str, Any], labels: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """Small deterministic scorecard for a hand-labelled internal evaluation set."""
    expected = {str(item.get("frame_key")): item for item in labels}
    solutions = {
        str(ref.get("frame_key")): solution
        for solution in portfolio.get("solutions", [])
        for ref in solution.get("root_cause_refs", [])
        if isinstance(ref, Mapping) and ref.get("frame_key")
    }
    formal = [key for key, label in expected.items() if label.get("expects_formal_advice", True)]
    covered = [key for key in formal if solutions.get(key, {}).get("recommendation_status") in {"confirmed", "conditional"}]
    source_backed = [key for key in covered if solutions[key].get("recommendation_level") == "code"]
    return {
        "formal_frame_count": len(formal),
        "formal_advice_coverage": len(covered) / len(formal) if formal else 1.0,
        "code_level_coverage": len(source_backed) / len(formal) if formal else 0.0,
        "missing_frame_keys": sorted(set(formal) - set(covered)),
        "reference_only_frame_count": sum(1 for item in solutions.values() if item.get("recommendation_status") == "reference_only"),
        "model_call_count": int((portfolio.get("metadata") or {}).get("model_attempts", 0)),
    }
