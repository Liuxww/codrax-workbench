from __future__ import annotations

from typing import Any, Dict, Mapping

from .knowledge_registry import KnowledgeRegistry


def validate_pending_card(card: Mapping[str, Any]) -> Dict[str, Any]:
    """Validate a proposed card without granting it production status."""
    candidate = dict(card)
    candidate["review_status"] = "pending"
    KnowledgeRegistry([candidate], registry_id="pending-validation")
    return {"valid": True, "review_status": "pending", "card_id": candidate["id"]}


def approve_card(card: Mapping[str, Any], *, reviewer: str) -> Dict[str, Any]:
    """Return an audited verified copy; caller owns controlled persistence."""
    if not reviewer.strip():
        raise ValueError("reviewer is required")
    candidate = dict(card)
    candidate["review_status"] = "verified"
    candidate["approved_by"] = reviewer
    KnowledgeRegistry([candidate], registry_id="approval-validation")
    return candidate
