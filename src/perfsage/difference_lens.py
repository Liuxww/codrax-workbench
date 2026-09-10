"""Portable, coverage-aware comparison lenses for system performance facts."""
from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Mapping, Tuple

from .cross_scope_contract import validate_cross_scope_input, validate_difference_lens_result
from .quality_gate import TestRunQualityGate


LENSES = (
    "gpu_submission", "lifecycle", "io_file", "caller", "compute_supply",
    "blocking_threads", "high_load_threads", "frame_func_info",
)

# Contract identifiers remain stable, while the report uses terminology that
# engineers recognise directly.
LENS_DISPLAY_NAMES = {
    "gpu_submission": "送显",
    "lifecycle": "生命周期",
    "io_file": "IO文件",
    "caller": "Caller",
    "compute_supply": "运行供给",
    "blocking_threads": "阻塞线程",
    "high_load_threads": "高负载线程",
    "frame_func_info": "函数信息",
}


def _scope_key(row: Mapping[str, Any], scope: str) -> Tuple[Any, ...]:
    if scope == "version":
        return ("version",)
    if scope == "application":
        return (row["app_name"],)
    if scope == "test_case":
        return (row["app_name"], row["test_scene_name"])
    if scope == "operation":
        return (row["app_name"], row["test_scene_name"], row["test_scene_trial_id"], row["operation_ordinal"])
    raise ValueError("unsupported DifferenceLens scope: %s" % scope)


def _context(row: Mapping[str, Any]) -> Mapping[str, Any]:
    value = row.get("perfsage_context")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return {}
    return value if isinstance(value, Mapping) else {}


def _cause_contexts(row: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    context = _context(row)
    values = []
    for cause in context.get("root_causes", []):
        if isinstance(cause, Mapping) and isinstance(cause.get("context"), Mapping):
            values.append(cause["context"])
    return values


class DifferenceLensAnalyzer:
    """Compare only facts actually extracted on both versions."""

    schema_version = "difference_lens_bundle/0.1"

    def analyze(self, context: Mapping[str, Any], scope: str = "version", quality_result: Mapping[str, Any] = None) -> Dict[str, Any]:
        context = validate_cross_scope_input(context)
        if scope not in {"version", "application", "test_case", "operation"}:
            raise ValueError("scope must be version/application/test_case/operation")
        quality = dict(quality_result or TestRunQualityGate().evaluate(context))
        included_trials = {
            (item["app_name"], item["test_scene_name"], item["test_scene_trial_id"])
            for item in quality.get("trials", []) if item.get("included_in_formal_statistics")
        }
        target = self._filter(context["target"], included_trials)
        baseline = self._filter(context["baseline"], included_trials)
        results = []
        for key in sorted(set(self._groups(target, scope)) | set(self._groups(baseline, scope)), key=str):
            target_group = self._groups(target, scope).get(key, {})
            baseline_group = self._groups(baseline, scope).get(key, {})
            for lens in LENSES:
                item = self._one(lens, scope, key, target_group, baseline_group)
                validate_difference_lens_result(item)
                results.append(item)
        return {
            "schema_version": self.schema_version,
            "scope": scope,
            "quality_gate": quality,
            "results": results,
            "diagnostics": {"result_count": len(results), "model_calls": 0},
        }

    def aggregate_states(self, context: Mapping[str, Any], scope: str,
                         quality_result: Mapping[str, Any] = None) -> List[Dict[str, Any]]:
        """Return mergeable exact states for batched application/version lenses."""
        context = validate_cross_scope_input(context)
        if scope not in {"version", "application"}:
            raise ValueError("mergeable states only support version/application")
        quality = dict(quality_result or TestRunQualityGate().evaluate(context))
        included_trials = {
            (item["app_name"], item["test_scene_name"], item["test_scene_trial_id"])
            for item in quality.get("trials", []) if item.get("included_in_formal_statistics")
        }
        target_groups = self._groups(self._filter(context["target"], included_trials), scope)
        baseline_groups = self._groups(self._filter(context["baseline"], included_trials), scope)
        states = []
        for key in sorted(set(target_groups) | set(baseline_groups), key=str):
            for lens in LENSES:
                states.append(self._state(lens, scope, key, target_groups.get(key, {}), baseline_groups.get(key, {})))
        return states

    def finalize_states(self, states: Iterable[Mapping[str, Any]], scope: str) -> Dict[str, Any]:
        """Merge batch states without reconstructing or retaining full-frame rows."""
        merged: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
        for raw in states:
            key = (str(raw["lens"]), tuple(raw["scope_key"]))
            item = merged.setdefault(key, {
                "lens": raw["lens"], "scope": scope, "scope_key": list(raw["scope_key"]),
                "statistical_unit": raw["statistical_unit"],
                "target_values": defaultdict(float), "baseline_values": defaultdict(float),
                "target_available": 0, "target_total": 0,
                "baseline_available": 0, "baseline_total": 0,
                "affected_jank_count": 0,
                "target_supply_weight": 0.0, "baseline_supply_weight": 0.0,
                "target_supply_weighted_sum": 0.0, "baseline_supply_weighted_sum": 0.0,
            })
            for side in ("target", "baseline"):
                item[side + "_available"] += int(raw[side + "_coverage"]["available_count"])
                item[side + "_total"] += int(raw[side + "_coverage"]["total_count"])
                if raw["lens"] == "compute_supply":
                    weight = float(raw.get(side + "_supply_weight", 0) or 0)
                    mean = float((raw.get(side + "_values") or {}).get("mean_supply", 0) or 0)
                    item[side + "_supply_weight"] += weight
                    item[side + "_supply_weighted_sum"] += mean * weight
                else:
                    for name, value in (raw.get(side + "_values") or {}).items():
                        item[side + "_values"][name] += float(value)
            item["affected_jank_count"] += int(raw.get("affected_jank_count", 0))
        results = []
        for item in merged.values():
            if item["lens"] == "compute_supply":
                for side in ("target", "baseline"):
                    weight = item[side + "_supply_weight"]
                    if weight > 0:
                        item[side + "_values"]["mean_supply"] = item[side + "_supply_weighted_sum"] / weight
            state = {
                "lens": item["lens"], "scope": scope, "scope_key": item["scope_key"],
                "statistical_unit": item["statistical_unit"],
                "target_values": dict(item["target_values"]), "baseline_values": dict(item["baseline_values"]),
                "target_coverage": {"available_count": item["target_available"], "total_count": item["target_total"]},
                "baseline_coverage": {"available_count": item["baseline_available"], "total_count": item["baseline_total"]},
                "affected_jank_count": item["affected_jank_count"],
            }
            result = self._result_from_state(state)
            validate_difference_lens_result(result)
            results.append(result)
        results.sort(key=lambda value: (str(value["scope_key"]), value["lens"]))
        return {"schema_version": "difference_lens_bundle/0.1", "scope": scope,
                "quality_gate": {}, "results": results,
                "diagnostics": {"result_count": len(results), "model_calls": 0, "batched": True}}

    @staticmethod
    def _filter(side: Mapping[str, Any], included_trials: set) -> Dict[str, List[Mapping[str, Any]]]:
        def keep(row):
            return (row["app_name"], row["test_scene_name"], row["test_scene_trial_id"]) in included_trials
        return {name: [row for row in side[name] if keep(row)] for name in ("frames", "jank_frames", "events")}

    @staticmethod
    def _groups(side: Mapping[str, List[Mapping[str, Any]]], scope: str) -> Dict[Tuple[Any, ...], Dict[str, List[Mapping[str, Any]]]]:
        result: Dict[Tuple[Any, ...], Dict[str, List[Mapping[str, Any]]]] = defaultdict(lambda: defaultdict(list))
        for table, rows in side.items():
            for row in rows:
                result[_scope_key(row, scope)][table].append(row)
        return result

    def _one(self, lens, scope, key, target, baseline):
        return self._result_from_state(self._state(lens, scope, key, target, baseline))

    def _state(self, lens, scope, key, target, baseline):
        if lens == "gpu_submission":
            target_values, target_coverage = self._gpu(target.get("frames", []))
            baseline_values, baseline_coverage = self._gpu(baseline.get("frames", []))
            target_weight = baseline_weight = 0.0
            unit = "full frame"
        elif lens == "lifecycle":
            target_values, target_coverage = self._lifecycle(target.get("events", []))
            baseline_values, baseline_coverage = self._lifecycle(baseline.get("events", []))
            target_weight = baseline_weight = 0.0
            unit = "lifecycle event duration ms"
        else:
            target_values, target_coverage, target_weight = self._advanced(lens, target.get("jank_frames", []), include_weight=True)
            baseline_values, baseline_coverage, baseline_weight = self._advanced(lens, baseline.get("jank_frames", []), include_weight=True)
            unit = "jank frame with extracted fact"
        return {"lens": lens, "scope": scope, "scope_key": list(key), "statistical_unit": unit,
                "target_values": target_values, "baseline_values": baseline_values,
                "target_coverage": target_coverage, "baseline_coverage": baseline_coverage,
                "target_supply_weight": target_weight, "baseline_supply_weight": baseline_weight,
                "affected_jank_count": self._affected(lens, target, target_values)}

    def _result_from_state(self, state):
        lens, scope, key = state["lens"], state["scope"], state["scope_key"]
        target_values, baseline_values = state["target_values"], state["baseline_values"]
        target_coverage, baseline_coverage = state["target_coverage"], state["baseline_coverage"]
        availability = self._availability(target_coverage, baseline_coverage)
        changes = self._changes(target_values, baseline_values) if target_coverage["available_count"] and baseline_coverage["available_count"] else []
        comparison_rows, comparison_total_count = self._comparison_rows(target_values, baseline_values)
        conclusion, route = self._conclusion(lens, availability, changes, target_coverage, baseline_coverage)
        return {
            "schema_version": "difference_lens_result/0.1", "lens": lens, "scope": scope,
            "statistical_unit": state["statistical_unit"], "target_coverage": target_coverage, "baseline_coverage": baseline_coverage,
            "availability": availability, "changes": changes, "affected_jank_count": state["affected_jank_count"],
            "counterexamples": [], "conclusion": conclusion, "recommendation_route": route,
            "comparison_rows": comparison_rows, "comparison_total_count": comparison_total_count,
            "scope_key": list(key),
        }

    @staticmethod
    def _gpu(rows: Iterable[Mapping[str, Any]]):
        rows = list(rows)
        values = defaultdict(float)
        available = 0
        for row in rows:
            if "is_display" in row and row["is_display"] is not None:
                available += 1
                values["gpu_submitted" if row["is_display"] else "gpu_not_submitted"] += 1
        return dict(values), {"available_count": available, "total_count": len(rows)}

    @staticmethod
    def _lifecycle(rows: Iterable[Mapping[str, Any]]):
        rows = [row for row in rows if row.get("status") in {"start", "resume", "pause", "stop"}]
        values = defaultdict(float)
        available = 0
        for row in rows:
            status = row.get("status")
            start = row.get("timestamp")
            end = row.get("end_timestamp")
            if start is None or end is None or float(end) < float(start):
                continue
            available += 1
            values[str(status)] += (float(end) - float(start)) / 1000.0
        return dict(values), {"available_count": available, "total_count": len(rows)}

    def _advanced(self, lens: str, rows: Iterable[Mapping[str, Any]], include_weight: bool = False):
        values = defaultdict(float)
        rows = list(rows)
        available = 0
        supply_weighted_sum = 0.0
        supply_running_time = 0.0
        field = {
            "io_file": "io_file", "caller": "blocking_threads", "compute_supply": "blocking_threads",
            "blocking_threads": "blocking_threads", "high_load_threads": "high_load_threads",
            "frame_func_info": "frame_func_info",
        }[lens]
        for row in rows:
            extracted = []
            for cause in _cause_contexts(row):
                if (cause.get("availability") or {}).get(field) != "available":
                    continue
                extracted.append(cause)
            if not extracted:
                continue
            available += 1
            seen = set()
            for cause in extracted:
                if lens == "compute_supply":
                    for item in cause.get("blocking_threads", []):
                        if item.get("mean_supply") is None:
                            continue
                        running_time = float(item.get("running_time", 0) or 0)
                        if running_time <= 0:
                            continue
                        signature = (
                            str(item.get("thread_name", "")),
                            float(item["mean_supply"]), running_time,
                        )
                        if signature in seen:
                            continue
                        seen.add(signature)
                        supply_weighted_sum += float(item["mean_supply"]) * running_time
                        supply_running_time += running_time
                    continue
                for item_key, amount in self._items(lens, cause):
                    dedupe = (item_key, amount)
                    if dedupe in seen:
                        continue
                    seen.add(dedupe)
                    values[item_key] += amount
        if lens == "compute_supply" and supply_running_time > 0:
            values["mean_supply"] = round(supply_weighted_sum / supply_running_time, 6)
        result = (dict(values), {"available_count": available, "total_count": len(rows)})
        return result + (supply_running_time,) if include_weight else result

    @staticmethod
    def _items(lens: str, cause: Mapping[str, Any]):
        if lens == "io_file":
            return [(str(item["path"]), float(item.get("count", 0))) for item in cause.get("io_file", []) if item.get("path")]
        if lens == "caller":
            return [(str(item["caller"]), 1.0) for item in cause.get("blocking_threads", []) if item.get("caller")]
        if lens == "compute_supply":
            return [("mean_supply", float(item["mean_supply"])) for item in cause.get("blocking_threads", []) if item.get("mean_supply") is not None and float(item.get("running_time", 0)) > 0]
        if lens == "blocking_threads":
            return [(str(item["thread_name"]), float(item.get("cost", 0))) for item in cause.get("blocking_threads", []) if item.get("thread_name")]
        if lens == "high_load_threads":
            return [(str(item["thread_name"]), float(item.get("cpu_load", 0))) for item in cause.get("high_load_threads", []) if item.get("thread_name")]
        if lens == "frame_func_info":
            return [(str(item["function_name"]), float(item.get("running_time", item.get("total_time", 0)))) for item in cause.get("frame_func_info", []) if item.get("function_name")]
        return []

    @staticmethod
    def _availability(target, baseline):
        if not target["total_count"] and not baseline["total_count"]:
            return "not_extracted"
        if target["available_count"] == target["total_count"] and baseline["available_count"] == baseline["total_count"]:
            return "available"
        if target["available_count"] or baseline["available_count"]:
            return "partial"
        return "not_extracted"

    @staticmethod
    def _changes(target: Mapping[str, float], baseline: Mapping[str, float]) -> List[Dict[str, Any]]:
        changes = []
        for item in set(target) | set(baseline):
            target_value, baseline_value = float(target.get(item, 0)), float(baseline.get(item, 0))
            if target_value == baseline_value:
                continue
            changes.append({"item": item, "target_value": round(target_value, 6), "baseline_value": round(baseline_value, 6), "delta": round(target_value - baseline_value, 6)})
        return sorted(changes, key=lambda item: (-abs(item["delta"]), str(item["item"])))[:5]

    @staticmethod
    def _comparison_rows(target: Mapping[str, float], baseline: Mapping[str, float], limit: int = 20):
        rows = [
            {
                "item": str(item), "target_value": round(float(target.get(item, 0)), 6),
                "baseline_value": round(float(baseline.get(item, 0)), 6),
                "delta": round(float(target.get(item, 0)) - float(baseline.get(item, 0)), 6),
            }
            for item in set(target) | set(baseline)
        ]
        rows.sort(key=lambda item: (-max(abs(item["target_value"]), abs(item["baseline_value"]), abs(item["delta"])), item["item"]))
        return rows[:limit], len(rows)

    @staticmethod
    def _affected(lens: str, target: Mapping[str, List[Mapping[str, Any]]], values: Mapping[str, float]) -> int:
        if lens != "gpu_submission":
            return len(target.get("jank_frames", [])) if values else 0
        jank_keys = {(str(row["trace_path_id"]), str(row["function_name"])) for row in target.get("jank_frames", [])}
        return sum(
            not bool(frame.get("is_display")) and (str(frame["trace_path_id"]), str(frame["function_name"])) in jank_keys
            for frame in target.get("frames", [])
        )

    @staticmethod
    def _conclusion(lens, availability, changes, target, baseline):
        display_name = LENS_DISPLAY_NAMES.get(lens, lens)
        if not target["available_count"] and not baseline["available_count"]:
            return "目标与基线均未提取%s事实，不能比较。" % display_name, "none"
        if not target["available_count"] or not baseline["available_count"]:
            return "一侧缺少%s事实；缺失不按0处理，当前只保留覆盖信息。" % display_name, "none"
        if not changes:
            return "在已提取样本中未发现%s的可见差异。" % display_name, "none"
        return "已发现%s的目标/基线差异；需结合代表帧取证后决定优化动作。" % display_name, "oss_query"
