"""Offline research radar: public abstracts become review-only technical cards.

This module is deliberately outside the frame-analysis path.  No candidate may
change an expert playbook or a runtime recommendation without human promotion.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional

from .model import ModelClient, ModelError


_TOPICS = {
    "scheduling": ("schedul", "latency", "critical path", "priority", "qos"),
    "synchronization": ("lock", "mutex", "futex", "concurren", "synchron"),
    "memory": ("memory", "cache", "gc", "garbage collection", "allocation"),
    "storage_io": ("storage", "file system", "i/o", "io ", "persistence"),
    "graphics_gpu": ("gpu", "render", "graphics", "shader", "frame"),
    "runtime_compiler": ("compiler", "jit", "profile-guided", "runtime"),
}
_CUES = ("we propose", "we present", "we introduce", "we design", "our approach", "our system")


def build_research_cards(
    records: Iterable[Mapping[str, Any]], *, model: Optional[ModelClient] = None
) -> List[Dict[str, Any]]:
    cards = []
    for raw in records:
        record = _normalize_record(raw)
        if not record:
            continue
        annotation = raw.get("curated_annotation") if isinstance(raw.get("curated_annotation"), Mapping) else _annotate_abstract(record, model)
        quote = str(annotation.get("verbatim_quote") or "")
        if quote not in record["abstract"]:
            annotation = _deterministic_annotation(record)
            quote = annotation["verbatim_quote"]
        fingerprint = hashlib.sha256(record["url"].encode("utf-8")).hexdigest()[:20]
        cards.append({
            "schema_version": 1,
            "id": "research-" + fingerprint,
            "review_status": "candidate",
            "promotion_policy": "never_auto_promote",
            "paper": record,
            "primary_evidence": {
                "source_location": "abstract",
                "verbatim_quote": quote,
                "quote_language": "original",
                "source_url": record["url"],
            },
            "technical_point": {
                "author_named_technique": annotation["author_named_technique"],
                "abstract_grounded_explanation": annotation["abstract_grounded_explanation"],
                "mechanism_steps": annotation["mechanism_steps"],
                "evidence_limit": "仅由摘要提炼；未阅读全文，不得补充摘要未陈述的算法细节。",
            },
            "topic_tags": _topic_tags(record),
            "perfsage_transfer_hypothesis": {
                "status": "unverified",
                "possible_internal_equivalent": "待工程师结合具体 Trace 与代码填写；不得自动变成优化动作。",
                "required_trace_facts": [],
                "do_not_claim": ["论文实验收益可直接迁移到当前设备", "论文机制已适配 Android 或内部系统"],
            },
            "scanned_at": datetime.now(timezone.utc).isoformat(),
        })
    return cards


def merge_candidate_library(existing: Mapping[str, Any], cards: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    prior = {str(item.get("id")): dict(item) for item in existing.get("cards", [])}
    for card in cards:
        card_id = str(card["id"])
        old = prior.get(card_id)
        # Never erase a human review decision during a later scan.
        if old and old.get("review_status") not in {"candidate", ""}:
            continue
        prior[card_id] = dict(card)
    return {
        "schema_version": 1,
        "purpose": "public research inspiration only; never read by frame runtime",
        "cards": sorted(prior.values(), key=lambda item: item.get("paper", {}).get("published_at", ""), reverse=True),
    }


def render_brief(library: Mapping[str, Any]) -> str:
    candidates = [item for item in library.get("cards", []) if item.get("review_status") == "candidate"]
    lines = ["# PerfSage 研究雷达", "", "以下均为摘要级研究启发，未进入优化建议或专家规则。", ""]
    for card in candidates:
        paper = card["paper"]
        point = card["technical_point"]
        lines.extend([
            "## " + paper["title"],
            "- 来源：" + paper["url"],
            "- 技术点：" + point["author_named_technique"],
            "- 原文摘录：“" + card["primary_evidence"]["verbatim_quote"] + "”",
            "- 摘要释义：" + point["abstract_grounded_explanation"],
            "- 标签：" + ", ".join(card["topic_tags"]),
            "",
        ])
    return "\n".join(lines) + "\n"


def _normalize_record(raw: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    title = " ".join(str(raw.get("title") or "").split())
    abstract = " ".join(str(raw.get("abstract") or "").split())
    url = str(raw.get("url") or raw.get("doi_url") or "").strip()
    if not title or not abstract or not url.startswith(("https://", "http://")):
        return None
    return {"title": title, "abstract": abstract, "url": url, "venue": str(raw.get("venue") or ""), "published_at": str(raw.get("published_at") or "")}


def _annotate_abstract(record: Mapping[str, str], model: Optional[ModelClient]) -> Dict[str, Any]:
    if model is None:
        return _deterministic_annotation(record)
    prompt = {
        "task": "只根据论文标题和摘要提炼技术点。不得使用外部知识或补充全文细节。",
        "paper": record,
        "output": {"verbatim_quote": "摘要中的一个完整原文句子", "author_named_technique": "作者提出的系统/方法/机制名称；没有名称则使用论文标题", "abstract_grounded_explanation": "中文，精确解释该句所说技术机制", "mechanism_steps": ["2到4条、只来自摘要的机制步骤"]},
        "constraints": ["verbatim_quote必须逐字来自abstract", "不得写降低负载、并行化、缓存等脱离论文机制的泛化建议", "摘要没有说的事实必须省略"],
    }
    try:
        value = model.generate_json([{"role": "user", "content": json.dumps(prompt, ensure_ascii=False)}])
        if isinstance(value, Mapping) and isinstance(value.get("mechanism_steps"), list):
            return {"verbatim_quote": str(value.get("verbatim_quote") or ""), "author_named_technique": str(value.get("author_named_technique") or record["title"]), "abstract_grounded_explanation": str(value.get("abstract_grounded_explanation") or ""), "mechanism_steps": [str(item) for item in value["mechanism_steps"][:4] if str(item).strip()]}
    except ModelError:
        pass
    return _deterministic_annotation(record)


def _deterministic_annotation(record: Mapping[str, str]) -> Dict[str, Any]:
    sentences = re.split(r"(?<=[.!?。])\s+", record["abstract"])
    quote = next((item for item in sentences if any(cue in item.lower() for cue in _CUES)), sentences[0])
    quote = quote.strip()[:600]
    return {"verbatim_quote": quote, "author_named_technique": record["title"], "abstract_grounded_explanation": "摘要原文明确提出：" + quote, "mechanism_steps": ["以摘要原文所述机制为准：" + quote]}


def _topic_tags(record: Mapping[str, str]) -> List[str]:
    text = (record["title"] + " " + record["abstract"]).lower()
    tags = [name for name, keywords in _TOPICS.items() if any(word in text for word in keywords)]
    return tags or ["general_systems"]
