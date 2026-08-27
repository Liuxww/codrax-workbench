from __future__ import annotations

from typing import Any, Dict

from .schemas import OptimizationProposal


class DeterministicScorer:
    def score(self, proposal: OptimizationProposal) -> OptimizationProposal:
        for solution in proposal.solutions:
            evidence = _clip(_evidence_score(solution))
            benefit = _clip(solution.get("benefit", 0.5))
            feasibility = _clip(solution.get("feasibility", 0.5))
            risk = _clip(solution.get("risk", 0.5))
            validation_difficulty = _clip(solution.get("validation_difficulty", 0.5))
            total = (
                evidence * 0.30
                + benefit * 0.25
                + feasibility * 0.20
                + (1.0 - risk) * 0.15
                + (1.0 - validation_difficulty) * 0.10
            )
            solution["score"] = round(total * 100, 2)
            solution["score_breakdown"] = {
                "evidence": round(evidence, 3),
                "benefit": round(benefit, 3),
                "feasibility": round(feasibility, 3),
                "risk": round(risk, 3),
                "validation_difficulty": round(validation_difficulty, 3),
            }
        proposal.solutions.sort(key=lambda item: item.get("score", 0), reverse=True)
        for rank, solution in enumerate(proposal.solutions, 1):
            solution["rank"] = rank
        return proposal


def _evidence_score(solution: Dict[str, Any]) -> float:
    refs = solution.get("evidence", [])
    return min(1.0, len(refs) / 2.0)


def _clip(value: Any) -> float:
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return 0.5

