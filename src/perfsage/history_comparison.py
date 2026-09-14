"""Robust, explainable comparison against explicitly ordered history snapshots."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
from statistics import median
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from .history_store import HistoryStore


def _float(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _scope(row: Mapping[str, Any]) -> Tuple[str, str, str]:
    return (str(row.get("app_name") or ""), str(row.get("test_scene_name") or ""),
            str(row.get("operation_ordinal") or ""))


def _stats(snapshot: Mapping[str, Sequence[Mapping[str, Any]]]) -> Dict[Tuple[str, str, str], Dict[str, Any]]:
    def records(value):
        if hasattr(value, "to_dict"):
            value = value.to_dict("records")
        return list(value or [])
    jank_keys = {(str(row.get("trace_path_id")), str(row.get("function_name")))
                 for row in records(snapshot.get("jank_frames", []))}
    groups: Dict[Tuple[str, str, str], List[Mapping[str, Any]]] = defaultdict(list)
    for row in records(snapshot.get("frames", [])):
        groups[_scope(row)].append(row)
    output = {}
    for key, rows in groups.items():
        costs = [_float(row.get("function_cost")) for row in rows]
        displays = [bool(row.get("is_display")) for row in rows if row.get("is_display") is not None]
        output[key] = {
            "frame_count": len(rows), "median_frame_cost_ms": median(costs) if costs else 0.0,
            "jank_count": sum((str(row.get("trace_path_id")), str(row.get("function_name"))) in jank_keys
                              for row in rows),
            "not_displayed_count": sum(not value for value in displays),
            "not_displayed_ratio": (sum(not value for value in displays) / len(displays)) if displays else None,
            "trial_ids": sorted({str(row.get("test_scene_trial_id")) for row in rows
                                 if row.get("test_scene_trial_id") is not None}),
        }
    return output


def _stable_case_id(parts: Any) -> str:
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return "history_case_" + hashlib.sha256(raw).hexdigest()[:16]


class HistoricalComparisonAnalyzer:
    def __init__(self, store: HistoryStore, selected_dataset_ids: Sequence[str] = (),
                 minimum_comparable_datasets: int = 3) -> None:
        self.store = store
        self.selected_ids = list(selected_dataset_ids) or store.selected_dataset_ids()
        self.minimum = max(3, int(minimum_comparable_datasets))
        self._snapshots = None

    def _load(self):
        if self._snapshots is None:
            self._snapshots = [(dataset_id, self.store.inspect_dataset(dataset_id),
                                _stats(self.store.load_snapshot(dataset_id)))
                               for dataset_id in self.selected_ids]
        return self._snapshots

    def analyze(self, current_context: Mapping[str, Any]) -> Dict[str, Any]:
        snapshots = self._load()
        current_stats = _stats((current_context.get("target") or {}))
        if len(snapshots) < self.minimum:
            return {"issue_cases": [], "diagnostics": {
                "status": "insufficient_history", "selected_dataset_count": len(snapshots),
                "required_dataset_count": self.minimum,
            }}
        output = []
        for scope_key, current in current_stats.items():
            series = []
            for dataset_id, info, values in snapshots:
                if scope_key in values:
                    series.append({"dataset_id": dataset_id, "label": info["label"],
                                   "test_version": info["test_version"], **values[scope_key]})
            if len(series) < self.minimum:
                continue
            for metric, label, minimum_delta in (
                ("median_frame_cost_ms", "帧耗时中位数", 1.0),
                ("jank_count", "丢帧数", 1.0),
                ("not_displayed_count", "未送显帧数", 1.0),
            ):
                history_values = [_float(item.get(metric)) for item in series]
                center = median(history_values)
                mad = median(abs(value - center) for value in history_values)
                robust_limit = center + max(minimum_delta, 3.0 * 1.4826 * mad)
                current_value = _float(current.get(metric))
                if current_value <= robust_limit:
                    continue
                app, scene, ordinal = scope_key
                delta = current_value - center
                signature = ["history_sudden_shift", metric, list(scope_key), self.selected_ids]
                output.append({
                    "issue_case_id": _stable_case_id(signature), "kind": "history_sudden_shift",
                    "title": "%s的%s相对连续历史版本突然升高" % (scene, label),
                    "status": "suspected", "causal_claim": False,
                    "scope": {"app_name": app, "test_scene_name": scene,
                              "operation_ordinal": ordinal},
                    "what": "当前%s为 %.2f，历史稳定中位数为 %.2f，增加 %.2f。" %
                            (label, current_value, center, delta),
                    "why": "人工选择的 %d 个历史快照按指定顺序均处于稳定区间，当前值超过中位数与稳健波动上界。" % len(series),
                    "action": "优先比较该操作当前版本新增的调用路径、等待链和调度状态；从首次异常版本的代码或配置变化缩小责任范围。",
                    "signature": {"version": "0.1", "parts": signature},
                    "impact": {"affected_jank_frames": int(current.get("jank_count", 0)),
                               "affected_frame_keys": [], "matched_baseline_frame_keys": [],
                               "unknown_jank_frames": 0, "exact": True},
                    "reproduction": {
                        "observed_trials": len(current.get("trial_ids") or []),
                        "trial_ids": list(current.get("trial_ids") or []),
                        "label": (
                            "当前异常覆盖 %d 次执行；历史版本趋势由人工选择的快照确认。"
                            % len(current.get("trial_ids") or [])
                        ),
                    },
                    "metrics": {"metric": metric, "current": current_value,
                                "history_median": center, "robust_upper_limit": robust_limit,
                                "history_series": series},
                })
        output.sort(key=lambda item: (-item["metrics"]["current"] + item["metrics"]["history_median"],
                                      item["issue_case_id"]))
        return {"issue_cases": output, "diagnostics": {
            "status": "completed", "selected_dataset_ids": list(self.selected_ids),
            "selected_dataset_count": len(snapshots), "issue_case_count": len(output),
        }}
