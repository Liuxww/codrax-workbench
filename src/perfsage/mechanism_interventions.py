"""Deterministic Android mechanism and intervention selection.

This module deliberately sits after upstream root-cause classification.  It
does not infer a root cause from a trace; it answers a narrower question:
given an already accepted category and its extracted facts, which published
Android mechanism and intervention are applicable, ruled out, or still need a
specific inspection before a change is claimed.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from importlib import resources
from typing import Any, Dict, List, Mapping, Sequence

from .aosp_source_map import load_android16_aosp_expansion, load_android16_aosp_mechanisms


class InterventionCatalogError(ValueError):
    pass


@lru_cache(maxsize=1)
def load_android16_interventions() -> List[Dict[str, Any]]:
    with resources.open_text(
        "perfsage.knowledge", "android16_interventions.json", encoding="utf-8"
    ) as handle:
        payload = json.load(handle)
    if payload.get("schema_version") != 1 or payload.get("platform") != "android16":
        raise InterventionCatalogError("unsupported Android16 intervention package")
    cards = [dict(card) for card in payload.get("cards", [])]
    ids = set()
    for card in cards:
        required = {"id", "category", "mechanism_id", "when", "mode", "actions", "risks"}
        missing = required.difference(card)
        if missing or card["id"] in ids:
            raise InterventionCatalogError("invalid intervention card: %s" % card.get("id"))
        if card["mode"] not in {"modify", "inspect", "abstain"}:
            raise InterventionCatalogError("invalid intervention mode: %s" % card["id"])
        ids.add(card["id"])
    return cards


def resolve_android16_intervention(
    category: str,
    facts: Mapping[str, Any],
    *,
    evidence: Sequence[str] = (),
    context: Mapping[str, Any] | None = None,
) -> Dict[str, Any]:
    """Return an auditable selected action card and mechanism evidence.

    ``when`` is a hard applicability gate.  ``evidence_any`` upgrades a card
    from a broad mechanism hint to a concrete action.  A higher scoring card
    wins only after all its gates hold; contradictory states are never offset
    by keyword counts.
    """
    context = context or {}
    text = _evidence_text(evidence, context)
    candidates = []
    for order, raw in enumerate(load_android16_interventions()):
        if raw["category"] != category:
            continue
        matched, hard_signals = _matches(raw.get("when") or {}, facts)
        if not matched:
            continue
        evidence_terms = [str(term).lower() for term in raw.get("evidence_any") or []]
        evidence_hits = [term for term in evidence_terms if _evidence_term_matches(term, text)]
        # A card that declares a mechanism-specific evidence discriminator is
        # ineligible until it sees that discriminator.  Its generic inspect
        # sibling remains eligible and makes the uncertainty explicit.
        if evidence_terms and not evidence_hits:
            continue
        score = len(hard_signals) * 30 + len(evidence_hits) * 12
        score += {"modify": 4, "inspect": 2, "abstain": 100}[raw["mode"]]
        candidates.append((score, order, raw, hard_signals, evidence_hits))
    candidates.sort(key=lambda item: (-item[0], item[1]))
    if not candidates:
        return {
            "status": "no_card",
            "mode": "inspect",
            "mechanism": _mechanism_evidence(category),
            "actions": [],
            "risks": [],
            "match_score": 0,
            "match_breakdown": [],
            "alternatives": [],
        }
    score, _, card, hard_signals, evidence_hits = candidates[0]
    return {
        "status": "selected",
        "intervention_id": card["id"],
        "mode": card["mode"],
        "mechanism": _mechanism_evidence_for_id(card["mechanism_id"]),
        "actions": list(card.get("actions") or []),
        "required_action_terms": list(card.get("required_action_terms") or []),
        "risks": list(card.get("risks") or []),
        "match_score": min(100, score),
        "match_breakdown": (
            [{"signal": "fact:%s" % key, "points": 30} for key in hard_signals]
            + [{"signal": "evidence:%s" % term, "points": 12} for term in evidence_hits]
        ),
        "alternatives": [
            {"intervention_id": item[2]["id"], "mode": item[2]["mode"], "score": min(100, item[0])}
            for item in candidates[1:4]
        ],
    }


def _matches(condition: Mapping[str, Any], facts: Mapping[str, Any]) -> tuple[bool, List[str]]:
    signals: List[str] = []
    for key, expected in condition.items():
        fact_key = key[:-3] if key.endswith("_in") else key
        value = facts.get(fact_key)
        if key.endswith("_in"):
            if value not in expected:
                return False, []
        elif value != expected:
            return False, []
        signals.append(fact_key)
    return True, signals


def _evidence_text(evidence: Sequence[str], context: Mapping[str, Any]) -> str:
    parts = [str(value) for value in evidence]
    for key in (
        "call_stack_functions", "frame_function_names", "main_blocked_functions",
        "phase_names", "resource_names", "gc_names", "scenarios", "io_files",
        "top_blocking_thread", "binder_calls",
    ):
        value = context.get(key)
        if value:
            parts.append(json.dumps(value, ensure_ascii=False, sort_keys=True))
    return re.sub(r"\s+", " ", " ".join(parts).lower())


def _evidence_term_matches(term: str, text: str) -> bool:
    """Avoid short English terms matching JSON field names (read in thread)."""
    if re.fullmatch(r"[a-z0-9 _.-]+", term):
        pattern = r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(term)
        return re.search(pattern, text) is not None
    return term in text


def _mechanism_evidence(category: str) -> List[Dict[str, Any]]:
    # Kept small: the existing branch-level references remain the primary
    # citation; this gives selection logic a mechanism identity and boundary.
    category_map = {
        "phase_high_load": ["ui_frame_traversal", "bufferqueue_and_fence"],
        "shader_compilation": ["hwui_render_submission"],
        "io_blocking": ["storage_assets"],
        "synchronous_binder": ["binder_message_loop"],
        "sleep_blocking": ["binder_message_loop", "synchronization"],
        "gc_long_pause": ["art_gc_and_jit"],
        "jit_compilation": ["art_gc_and_jit"],
    }
    return [
        item for mechanism_id in category_map.get(category, [])
        if (item := _mechanism_evidence_for_id(mechanism_id))
    ]


def _mechanism_evidence_for_id(mechanism_id: str) -> Dict[str, Any]:
    mechanism = load_android16_aosp_mechanisms().get(mechanism_id)
    if mechanism:
        return {
            "id": mechanism_id,
            "kind": "mechanism",
            "call_edges": list(mechanism.get("call_edges") or []),
            "control_points": list(mechanism.get("control_points") or []),
            "evidence_boundary": str(mechanism.get("evidence_boundary") or ""),
        }
    pack = load_android16_aosp_expansion().get(mechanism_id)
    if pack:
        return {"id": mechanism_id, "kind": "source_pack", "purpose": pack.get("purpose", "")}
    return {}
