"""Offline research radar and high-confidence runtime research inspiration.

Broadly fetched papers remain review-only. A paper may enter the report either
after human review, or through the stricter top-venue + exact-problem gate. It
never changes the deterministic root cause or promised benefit.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from functools import lru_cache
from importlib import resources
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

# These profiles intentionally omit broad categories such as phase_high_load.
# Every group must match the paper title/abstract, which prevents a generic
# systems paper from being attached merely because it mentions "performance".
_EXACT_PROBLEM_PROFILES = {
    "priority_inversion": (("priority inversion",), ("priority inheritance", "priority donation", "scheduler")),
    "cpu_scheduling_delay": (("scheduler", "scheduling"), ("latency", "deadline", "tail latency")),
    "compute_supply_shortage": (("cpu contention", "resource contention", "resource interference"), ("latency", "performance")),
    "sleep_blocking": (("blocking", "wakeup", "wait latency"), ("critical path", "latency", "scheduler")),
    "lock_contention": (("lock contention", "mutex contention", "futex"), ("latency", "performance", "scalability")),
    "io_blocking": (("storage", "file system", "i/o latency", "io latency"), ("latency", "blocking", "tail")),
    "gc_long_pause": (("garbage collection", "garbage collector"), ("pause", "latency", "tail")),
    "jit_compilation": (("just-in-time", "jit compilation", "jit compiler"), ("runtime", "compiler", "latency")),
    "shader_compilation": (("shader",), ("compilation", "compiler", "pipeline")),
    "gpu_long_task": (("gpu", "graphics", "rendering"), ("latency", "frame", "performance")),
    "synchronous_binder": (("binder", "rpc"), ("synchronous", "blocking", "latency")),
}


def select_reviewed_inspirations(
    category: str,
    evidence_identity: Mapping[str, Any],
    cause_name: str,
    *,
    limit: int = 1,
    minimum_match_score: int = 0,
) -> List[Dict[str, Any]]:
    """Attach reviewed or exact-matched top-tier research to one problem."""
    object_name = _research_object(evidence_identity, cause_name)
    eligible = []
    for card in _runtime_research_cards():
        if category not in card.get("categories", []):
            continue
        if not _card_matches_evidence(card, evidence_identity):
            continue
        is_reserve = card.get("admission") == "top_venue_exact_match"
        score = int(card.get("match_score") or (88 if is_reserve else 75))
        if score < int(minimum_match_score):
            continue
        eligible.append((score, {
            "research_id": str(card["id"]),
            "status": "technology_reserve" if is_reserve else "engineering_inspiration",
            "readiness": "research_transfer_to_assess" if is_reserve else "reviewed_inspiration",
            "match_confidence": "high" if is_reserve else "reviewed",
            "title": str(card["title"]),
            "venue": str(card.get("venue") or ""),
            "published_at": str(card.get("published_at") or ""),
            "url": str(card["url"]),
            "technique": str(card["technique"]),
            "abstract_excerpt": str(card.get("abstract_excerpt") or ""),
            "core_technical_points": list(
                (card.get("full_text_findings") or {}).get("mechanism") or []
            ),
            "source_sections": list(
                (card.get("full_text_findings") or {}).get("source_sections") or []
            ),
            "application_to_current_problem": str(card["application_template"]).format(object=object_name),
            "match_basis": "%s；根因类别=%s；当前证据对象=%s" % (
                "顶会/顶刊且论文所解决问题与当前根因精确匹配" if is_reserve else "人工审核知识卡",
                category,
                object_name,
            ),
            "boundary": str(
                (card.get("full_text_findings") or {}).get("transfer_boundary")
                or "可作为技术储备和方案启发；不代表已在Android或当前设备验证，不复用论文收益数字。"
            ),
        }))
    eligible.sort(key=lambda item: (-item[0], item[1]["research_id"]))
    return [item for _score, item in eligible[:max(0, int(limit))]]


@lru_cache(maxsize=1)
def _runtime_research_cards() -> tuple:
    cards = []
    for filename in (
        "research_inspirations.json",
        "deep_read_research.json",
        "auto_research_inspirations.json",
    ):
        try:
            try:
                text = resources.files("perfsage.knowledge").joinpath(filename).read_text(encoding="utf-8")
            except AttributeError:  # Python 3.8 internal runtime
                text = resources.read_text("perfsage.knowledge", filename, encoding="utf-8")
            cards.extend(json.loads(text).get("cards", []))
        except (FileNotFoundError, json.JSONDecodeError):
            continue
    # A reviewed entry wins over an automatically admitted duplicate.
    unique = {}
    for card in reversed(cards):
        unique[str(card.get("url") or card.get("id"))] = card
    return tuple(unique.values())


def _card_matches_evidence(card: Mapping[str, Any], evidence: Mapping[str, Any]) -> bool:
    rule = card.get("required_evidence") or {}
    for key in rule.get("all_keys", []):
        if evidence.get(key) in (None, "", [], {}):
            return False
    for key, expected in (rule.get("equals") or {}).items():
        if str(evidence.get(key) or "").lower() != str(expected).lower():
            return False
    for key, threshold in (rule.get("minimums") or {}).items():
        try:
            if float(evidence.get(key) or 0) < float(threshold):
                return False
        except (TypeError, ValueError):
            return False
    return True


def build_top_venue_runtime_catalog(
    library: Mapping[str, Any], venue_allowlist: Iterable[str]
) -> Dict[str, Any]:
    """Build the small runtime catalog; never expose the broad candidate set."""
    allowlist = {_normalize_venue(value) for value in venue_allowlist if str(value).strip()}
    cards = []
    for candidate in library.get("cards", []):
        paper = candidate.get("paper") or {}
        if candidate.get("review_status") != "candidate" or not _is_top_venue_paper(paper, allowlist):
            continue
        text = " ".join((str(paper.get("title") or ""), str(paper.get("abstract") or ""))).lower()
        categories = [
            category for category, groups in _EXACT_PROBLEM_PROFILES.items()
            if all(any(term in text for term in group) for group in groups)
        ]
        if not categories:
            continue
        point = candidate.get("technical_point") or {}
        evidence = candidate.get("primary_evidence") or {}
        technique = str(point.get("author_named_technique") or paper.get("title") or "")
        cards.append({
            "id": str(candidate.get("id") or ""),
            "admission": "top_venue_exact_match",
            "match_score": 88,
            "title": str(paper.get("title") or ""),
            "venue": str(paper.get("venue") or paper.get("source_query") or ""),
            "published_at": str(paper.get("published_at") or ""),
            "url": str(paper.get("url") or ""),
            "categories": categories,
            "technique": technique,
            "abstract_excerpt": str(evidence.get("verbatim_quote") or ""),
            "application_template": "当前证据对象“{object}”与论文处理的问题一致；可将%s作为技术储备，先设计最小原型并用当前帧指标验证迁移价值。" % technique,
        })
    return {
        "schema_version": 1,
        "policy": "top venue/journal plus exact deterministic problem match; technology reserve only",
        "cards": cards,
    }


def _is_top_venue_paper(paper: Mapping[str, Any], allowlist: set) -> bool:
    source_id = str(paper.get("source_id") or "")
    source_query = _normalize_venue(paper.get("source_query") or "")
    venue = _normalize_venue(paper.get("venue") or "")
    return (
        source_id == "openalex-top-venues" and source_query in allowlist
    ) or venue in allowlist


def _normalize_venue(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()


def _research_object(evidence_identity: Mapping[str, Any], cause_name: str) -> str:
    preferred = (
        "io_path", "blocking_thread", "waiting_lock", "kernel_caller",
        "frame_function", "phase_name", "high_load_thread", "shader_identity",
    )
    for key in preferred:
        value = evidence_identity.get(key)
        if value not in (None, "", [], {}):
            return str(value)
    return str(cause_name or "当前性能问题")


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
    record = {
        "title": title, "abstract": abstract, "url": url,
        "venue": str(raw.get("venue") or ""), "published_at": str(raw.get("published_at") or ""),
    }
    # Provenance is retained in the review library so a curator can distinguish
    # an arXiv preprint from a venue-filtered metadata record.
    for field in ("source_id", "source_query", "doi_url", "authors"):
        if raw.get(field):
            record[field] = raw[field]
    return record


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
