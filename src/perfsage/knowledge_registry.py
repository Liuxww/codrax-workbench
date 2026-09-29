from __future__ import annotations

import json
from copy import deepcopy
from importlib import resources
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence


class KnowledgeCardError(ValueError):
    pass


class KnowledgeRegistry:
    """Local-only versioned solution knowledge. It never discovers root causes."""

    def __init__(self, cards: Sequence[Mapping[str, Any]], *, registry_id: str = "builtin-android16"):
        self.registry_id = registry_id
        self.cards = [_normalize_card(card) for card in cards]
        _validate_cards(self.cards)

    @classmethod
    def bundled_android16(cls) -> "KnowledgeRegistry":
        with resources.open_text("perfsage.knowledge", "solution_patterns.json", encoding="utf-8") as handle:
            return cls(_attach_official_sources(json.load(handle), "android16"), registry_id="builtin-android16")

    @classmethod
    def bundled_harmony(cls) -> "KnowledgeRegistry":
        """Public HarmonyOS mechanism knowledge only; never a private-code locator."""
        with resources.open_text("perfsage.knowledge", "harmony_solution_patterns.json", encoding="utf-8") as handle:
            return cls(_attach_official_sources(json.load(handle), "harmony"), registry_id="builtin-harmony")

    @classmethod
    def bundled(cls, platform: str) -> "KnowledgeRegistry":
        if platform == "android16":
            return cls.bundled_android16()
        if platform == "harmony":
            return cls.bundled_harmony()
        raise KnowledgeCardError("no bundled knowledge package for platform: %s" % platform)

    @staticmethod
    def official_sources(platform: str) -> Dict[str, List[Dict[str, str]]]:
        """Auditable public-source catalog; OpenHarmony and HarmonyOS differ."""
        with resources.open_text("perfsage.knowledge", "official_sources.json", encoding="utf-8") as handle:
            sources = json.load(handle)
        if platform not in sources:
            raise KnowledgeCardError("no official source catalog for platform: %s" % platform)
        return deepcopy(sources[platform])

    @classmethod
    def from_files(cls, files: Iterable[Path], *, include_pending: bool = False) -> "KnowledgeRegistry":
        cards: List[Dict[str, Any]] = []
        for path in files:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
            values = raw.get("cards", raw if isinstance(raw, list) else [])
            for card in values:
                if include_pending or card.get("review_status") in {"verified", "builtin"}:
                    cards.append(dict(card))
        return cls(cards, registry_id="external")

    @classmethod
    def merge(cls, registries: Sequence["KnowledgeRegistry"]) -> "KnowledgeRegistry":
        result: Dict[str, Dict[str, Any]] = {}
        for registry in registries:
            for card in registry.cards:
                for target in card.get("supersedes", []):
                    if target in result and card.get("review_status") == "verified":
                        result.pop(target)
                if card["id"] in result:
                    raise KnowledgeCardError("duplicate knowledge card id: %s" % card["id"])
                result[card["id"]] = deepcopy(card)
        return cls(list(result.values()), registry_id="merged")

    def match(self, category: str, *, platform: str = "android16", limit: int = 5) -> List[Dict[str, Any]]:
        exact = [card for card in self.cards if category in card["categories"] and card["platform"] in {platform, "common"}]
        wildcard = [card for card in self.cards if "*" in card["categories"] and card["platform"] in {platform, "common"}]
        return deepcopy((exact or wildcard)[:limit])


def _normalize_card(raw: Mapping[str, Any]) -> Dict[str, Any]:
    card = deepcopy(dict(raw))
    card.setdefault("schema_version", 1)
    card.setdefault("platform", "android16")
    card.setdefault("review_status", "builtin")
    card.setdefault("solution_required_facts", [])
    card.setdefault("trace_queries", [])
    card.setdefault("code_search_targets", [])
    return card


def _attach_official_sources(cards: Sequence[Mapping[str, Any]], platform: str) -> List[Dict[str, Any]]:
    with resources.open_text("perfsage.knowledge", "official_sources.json", encoding="utf-8") as handle:
        sources = json.load(handle).get(platform, {})
    enriched: List[Dict[str, Any]] = []
    for raw in cards:
        card = deepcopy(dict(raw))
        references: List[Dict[str, str]] = []
        topics = card.get("source_topics") or _source_topics_for_card(card, platform)
        if "priority_inversion" in set(card.get("categories") or []):
            topics = list(topics) + [
                "priority_inheritance", "task_profiles", "performance_hints", "pi_locks"
            ]
        for topic in topics:
            references.extend(sources.get(topic, []))
        card["official_sources"] = references
        enriched.append(card)
    return enriched


def _source_topics_for_card(card: Mapping[str, Any], platform: str) -> List[str]:
    if platform != "android16":
        return []
    categories = set(card.get("categories") or [])
    topics: List[str] = []
    if categories.intersection({"phase_high_load", "gpu_long_task", "synchronous_binder"}):
        topics.append("rendering")
    if categories.intersection({"priority_inversion", "cpu_scheduling_delay", "compute_supply_shortage", "sleep_blocking", "lock_contention"}):
        topics.append("scheduling")
    if categories.intersection({"io_blocking", "gc_long_pause"}):
        topics.append("memory")
    if "jit_compilation" in categories:
        topics.append("profiles")
    if "shader_compilation" in categories:
        topics.append("shader")
    return topics


def _validate_cards(cards: Sequence[Mapping[str, Any]]) -> None:
    ids = set()
    required = {"schema_version", "id", "platform", "categories", "candidate_actions", "required_checks", "prohibited_claims", "recovery_ratio", "review_status"}
    for index, card in enumerate(cards):
        missing = sorted(required.difference(card))
        if missing:
            raise KnowledgeCardError("card %d missing fields: %s" % (index, ", ".join(missing)))
        if card["id"] in ids:
            raise KnowledgeCardError("duplicate knowledge card id: %s" % card["id"])
        ids.add(card["id"])
        low = card["recovery_ratio"].get("low")
        high = card["recovery_ratio"].get("high")
        if not isinstance(low, (int, float)) or not isinstance(high, (int, float)) or not 0 <= low <= high <= 1:
            raise KnowledgeCardError("card %s has invalid recovery_ratio" % card["id"])
