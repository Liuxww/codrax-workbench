"""Minimal, deterministic facts used by progressive cross-frame diagnosis.

The provider returns raw names and ordered trees.  PerfSage owns validation,
normalisation and aggregation so production adapters stay deliberately small.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import re
import math
from typing import Any, Dict, Iterable, List, Mapping, MutableSet, Sequence, Tuple


SCHEDULER_STATES = {"running", "runnable", "sleep", "d", "io"}
_PROTECTED_NUMBERS = re.compile(
    r"(?i)(android\s*\d+|h26[45]|av1|gles\s*\d+|vulkan\s*\d+(?:\.\d+)*)"
)
_NUMBER = re.compile(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?")
_THREAD_INSTANCE = re.compile(r"(?i)(?<=thread[_\-])\d+")


class ProgressiveFactError(ValueError):
    """A trace fact cannot be trusted by deterministic analysis."""

    def __init__(self, message: str, *, fact_type: str, path: str = "") -> None:
        super().__init__(message)
        self.fact_type = fact_type
        self.path = path

    def diagnostic(self) -> Dict[str, Any]:
        return {
            "stage": "progressive_fact_validation",
            "status": "failed",
            "reason_code": "TRACE_FACT_INVALID",
            "fact_type": self.fact_type,
            "path": self.path,
            "remediation": "按最小树契约返回原始节点；不要返回累计统计或以名称作为JSON键",
        }


def canonicalize_dynamic_name(value: Any) -> Dict[str, Any]:
    """Keep the raw value while replacing likely instance numbers.

    Semantic version/codec/API numbers are protected.  Dynamic values are
    retained separately, so aggregation never destroys useful distributions.
    """
    raw = str(value or "").strip()
    if not raw:
        return {"raw": "", "template": "", "dynamic_tokens": []}
    protected: Dict[str, str] = {}

    def protect(match: re.Match) -> str:
        key = "\x00P%d\x00" % len(protected)
        protected[key] = match.group(0)
        return key

    working = _PROTECTED_NUMBERS.sub(protect, raw)
    tokens: List[Dict[str, Any]] = []

    def thread_repl(match: re.Match) -> str:
        tokens.append({"kind": "thread_instance", "value": int(match.group(0))})
        return "<instance>"

    working = _THREAD_INSTANCE.sub(thread_repl, working)

    def number_repl(match: re.Match) -> str:
        text = match.group(0)
        try:
            value_out: Any = float(text) if "." in text else int(text)
        except ValueError:
            value_out = text
        tokens.append({"kind": "number", "value": value_out})
        return "<number>"

    working = _NUMBER.sub(number_repl, working)
    for key, text in protected.items():
        working = working.replace(key, text)
    return {"raw": raw, "template": working, "dynamic_tokens": tokens}


def _number(node: Mapping[str, Any], name: str, fact_type: str, path: str) -> float:
    value = node.get(name)
    if isinstance(value, bool):
        raise ProgressiveFactError("%s must be numeric" % name, fact_type=fact_type, path=path)
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ProgressiveFactError("%s must be numeric" % name, fact_type=fact_type, path=path)
    if not math.isfinite(result) or result < 0:
        raise ProgressiveFactError("%s must be non-negative" % name, fact_type=fact_type, path=path)
    return result


def _children(node: Mapping[str, Any], fact_type: str, path: str) -> Sequence[Mapping[str, Any]]:
    children = node.get("children", [])
    if not isinstance(children, list) or any(not isinstance(item, Mapping) for item in children):
        raise ProgressiveFactError("children must be list[object]", fact_type=fact_type, path=path)
    return children


def validate_call_tree(payload: Mapping[str, Any]) -> Dict[str, Any]:
    fact_type = "frame_call_tree"
    if not isinstance(payload, Mapping):
        raise ProgressiveFactError("call tree must be an object", fact_type=fact_type)
    if payload.get("schema_version") != "frame_call_tree/0.1":
        raise ProgressiveFactError(
            "schema_version must be frame_call_tree/0.1",
            fact_type=fact_type, path="schema_version",
        )
    threads = payload.get("threads")
    if not isinstance(threads, list) or not threads:
        raise ProgressiveFactError("threads must be a non-empty list", fact_type=fact_type, path="threads")
    seen: MutableSet[str] = set()
    normalised_threads = []

    def visit(node: Mapping[str, Any], path: str) -> Dict[str, Any]:
        node_id = str(node.get("node_id") or "")
        name = str(node.get("event_name") or "").strip()
        if not node_id or not name:
            raise ProgressiveFactError("node_id and event_name are required", fact_type=fact_type, path=path)
        if node_id in seen:
            raise ProgressiveFactError("node_id must be unique", fact_type=fact_type, path=path)
        seen.add(node_id)
        start = _number(node, "start_time_us", fact_type, path)
        duration = _number(node, "duration_us", fact_type, path)
        children = [visit(child, "%s.children[%d]" % (path, i))
                    for i, child in enumerate(_children(node, fact_type, path))]
        children.sort(key=lambda item: (item["start_time_us"], item["node_id"]))
        states = {}
        for field in ('running_time_ms','runnable_time_ms','sleep_time_ms',
                      'uninterruptible_sleep_time_ms','io_wait_time_ms'):
            if node.get(field) is not None:
                states[field] = _number(node, field, fact_type, path + '.' + field)
        if sum(states.values()) * 1000 > duration + 1e-6:
            raise ProgressiveFactError('scheduler totals exceed function interval', fact_type=fact_type,path=path)
        return {
            "node_id": node_id, "event_name": name,
            "canonical_name": canonicalize_dynamic_name(name),
            "start_time_us": start, "duration_us": duration, "children": children, **states,
        }

    for index, thread in enumerate(threads):
        if not isinstance(thread, Mapping):
            raise ProgressiveFactError("thread must be an object", fact_type=fact_type,
                                       path="threads[%d]" % index)
        role = str(thread.get("thread_role") or "").strip()
        if role not in {"main", "render_thread"}:
            raise ProgressiveFactError("thread_role must be main or render_thread",
                                       fact_type=fact_type, path="threads[%d].thread_role" % index)
        roots = thread.get("roots")
        if not isinstance(roots, list):
            raise ProgressiveFactError("roots must be a list", fact_type=fact_type,
                                       path="threads[%d].roots" % index)
        normalised_threads.append({
            "thread_role": role, "thread_id": thread.get("thread_id"),
            "thread_name": str(thread.get("thread_name") or ""),
            "roots": [visit(root, "threads[%d].roots[%d]" % (index, i))
                      for i, root in enumerate(roots)],
        })
    return {"schema_version": "frame_call_tree/0.1", "threads": normalised_threads}


def validate_wakeup_tree(payload: Mapping[str, Any]) -> Dict[str, Any]:
    fact_type = "frame_wakeup_tree"
    if not isinstance(payload, Mapping):
        raise ProgressiveFactError("wakeup tree must be an object", fact_type=fact_type)
    if payload.get("schema_version") != "frame_wakeup_tree/0.1":
        raise ProgressiveFactError(
            "schema_version must be frame_wakeup_tree/0.1",
            fact_type=fact_type, path="schema_version",
        )
    if payload.get("direction") != "blocked_thread_to_upstream_dependency":
        raise ProgressiveFactError(
            "direction must be blocked_thread_to_upstream_dependency",
            fact_type=fact_type, path="direction",
        )
    roots = payload.get("roots")
    if not isinstance(roots, list):
        raise ProgressiveFactError("roots must be a list", fact_type=fact_type, path="roots")
    seen: MutableSet[str] = set()

    def visit(node: Mapping[str, Any], path: str) -> Dict[str, Any]:
        node_id = str(node.get("node_id") or "")
        thread_name = str(node.get("thread_name") or "").strip()
        if not node_id or not thread_name or node.get("thread_id") is None:
            raise ProgressiveFactError("node_id, thread_id and thread_name are required",
                                       fact_type=fact_type, path=path)
        if node_id in seen:
            raise ProgressiveFactError("node_id must be unique", fact_type=fact_type, path=path)
        seen.add(node_id)
        start = _number(node, "dependency_start_time_us", fact_type, path)
        end = _number(node, "dependency_end_time_us", fact_type, path)
        if end < start:
            raise ProgressiveFactError("dependency end precedes start", fact_type=fact_type, path=path)
        slices = node.get("scheduler_slices", [])
        if not isinstance(slices, list) or any(not isinstance(item, Mapping) for item in slices):
            raise ProgressiveFactError("scheduler_slices must be list[object]",
                                       fact_type=fact_type, path=path + ".scheduler_slices")
        normalised_slices = []
        previous_end = None
        for i, item in enumerate(sorted(slices, key=lambda value: float(value.get("start_time_us", 0)))):
            state = str(item.get("state") or "").lower()
            if state not in SCHEDULER_STATES:
                raise ProgressiveFactError("unsupported scheduler state", fact_type=fact_type,
                                           path="%s.scheduler_slices[%d].state" % (path, i))
            slice_start = _number(item, "start_time_us", fact_type, path)
            duration = _number(item, "duration_us", fact_type, path)
            if previous_end is not None and slice_start < previous_end:
                raise ProgressiveFactError("scheduler slices overlap", fact_type=fact_type, path=path)
            previous_end = slice_start + duration
            normalised_slices.append({"state": state, "start_time_us": slice_start,
                                      "duration_us": duration})
        children = [visit(child, "%s.children[%d]" % (path, i))
                    for i, child in enumerate(_children(node, fact_type, path))]
        children.sort(key=lambda item: (item["dependency_start_time_us"], item["node_id"]))
        # Aggregate-only providers cannot furnish state slice timestamps. Keep
        # totals distinct; never synthesize a timeline from these measurements.
        totals = node.get("scheduler_totals_us", {})
        if not isinstance(totals, Mapping):
            raise ProgressiveFactError("scheduler_totals_us must be an object", fact_type=fact_type, path=path)
        for state in totals:
            if state not in SCHEDULER_STATES:
                raise ProgressiveFactError("unsupported scheduler state", fact_type=fact_type, path=path)
            _number(totals, state, fact_type, path + '.scheduler_totals_us')
        return {
            "node_id": node_id, "thread_id": node.get("thread_id"),
            "thread_name": thread_name,
            "canonical_thread_name": canonicalize_dynamic_name(thread_name),
            "dependency_start_time_us": start, "dependency_end_time_us": end,
            "scheduler_slices": normalised_slices, "children": children,
            "scheduler_totals_us": dict(totals),
            "analysis_scope_root": node.get("analysis_scope_root") is True,
        }

    return {
        "schema_version": "frame_wakeup_tree/0.1",
        "direction": "blocked_thread_to_upstream_dependency",
        "roots": [visit(root, "roots[%d]" % i) for i, root in enumerate(roots)],
    }


def call_tree_features(payload: Mapping[str, Any]) -> List[Dict[str, Any]]:
    tree = validate_call_tree(payload)
    aggregate: Dict[Tuple[str, str], Dict[str, Any]] = {}

    def visit(node: Mapping[str, Any], role: str, path: Tuple[str, ...]) -> None:
        template = node["canonical_name"]["template"]
        current = path + (template,)
        key = (role, " > ".join(current))
        item = aggregate.setdefault(key, {"thread_role": role, "path": list(current),
                                          "count": 0, "total_duration_us": 0.0,
                                          "max_duration_us": 0.0,
                                          "raw_examples": []})
        item["count"] += 1
        item["total_duration_us"] += node["duration_us"]
        item["max_duration_us"] = max(item["max_duration_us"], node["duration_us"])
        raw = node["canonical_name"]["raw"]
        if raw not in item["raw_examples"] and len(item["raw_examples"]) < 3:
            item["raw_examples"].append(raw)
        for child in node["children"]:
            visit(child, role, current)

    for thread in tree["threads"]:
        for root in thread["roots"]:
            visit(root, thread["thread_role"], ())
    return sorted(aggregate.values(), key=lambda item: (-item["total_duration_us"], item["path"]))


def wakeup_tree_features(payload: Mapping[str, Any]) -> List[Dict[str, Any]]:
    tree = validate_wakeup_tree(payload)
    aggregate: Dict[Tuple[str, str], Dict[str, Any]] = {}

    def visit(node: Mapping[str, Any], parent: str) -> None:
        current = node["canonical_thread_name"]["template"]
        key = (parent, current)
        item = aggregate.setdefault(key, {
            "blocked_thread": parent, "dependency_thread": current,
            "occurrences": 0, "dependency_duration_us": 0.0,
            "scheduler_state_us": defaultdict(float), "raw_thread_examples": [],
        })
        item["occurrences"] += 1
        item["dependency_duration_us"] += (
            node["dependency_end_time_us"] - node["dependency_start_time_us"]
        )
        for scheduler_slice in node["scheduler_slices"]:
            item["scheduler_state_us"][scheduler_slice["state"]] += scheduler_slice["duration_us"]
        if not node["scheduler_slices"]:
            for state, duration in node.get("scheduler_totals_us", {}).items():
                item["scheduler_state_us"][state] += duration
        raw = node["canonical_thread_name"]["raw"]
        if raw not in item["raw_thread_examples"] and len(item["raw_thread_examples"]) < 3:
            item["raw_thread_examples"].append(raw)
        for child in node["children"]:
            visit(child, current)

    for root in tree["roots"]:
        if root.get('analysis_scope_root'):
            for child in root['children']:
                visit(child, root['canonical_thread_name']['template'])
        else:
            visit(root, "<frame_root>")
    result = []
    for item in aggregate.values():
        item["scheduler_state_us"] = dict(item["scheduler_state_us"])
        result.append(item)
    return sorted(result, key=lambda item: (-item["dependency_duration_us"],
                                            item["blocked_thread"], item["dependency_thread"]))
