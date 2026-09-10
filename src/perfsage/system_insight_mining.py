"""Explainable cross-scope insight algorithms for raw Android frame facts."""
from __future__ import annotations

from collections import defaultdict
import json
from statistics import median
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

from .cross_scope_contract import (
    validate_cross_scope_input,
    validate_insight_card,
    validate_oss_fact_request,
)
from .quality_gate import PRACTICAL_DELTA_MS, TestRunQualityGate


FRAME_BUDGET_MS = 16.6667
ROBUST_Z_THRESHOLD = 3.5
MIN_OUTLIER_SAMPLES = 8
MIN_SIGNAL_SUPPORT = 5
MIN_SIGNAL_COHORT = 5
MIN_SIGNAL_LIFT = 1.5
MIN_SIGNAL_RISK_DELTA = 0.10
MIN_SEQUENCE_LENGTH = 3

SCHEDULING_METRICS = (
    ("running_time", "UI线程Running", "对比frame_func_info中目标版本累计Running增长最大的前三个函数，定位新增计算或调用次数增长"),
    ("runnable_time", "UI线程Runnable", "检查同时间窗Top负载线程及主线程优先级，定位CPU竞争来源"),
    ("sleep_time", "UI线程Sleep", "检查阻塞主线程的线程、锁等待和同步Binder耗时，定位最长阻塞链"),
    ("interrupt_sleep_time", "UI线程D状态", "检查最长D状态线程的caller和等待资源，定位内核阻塞来源"),
    ("io_cost", "UI线程IO", "对比目标与基线IO文件及访问次数，优先定位新增或次数增长最多的文件"),
    ("rt_running_time", "RenderThread Running", "对比RenderThread函数累计耗时，定位新增渲染计算或调用次数增长"),
    ("rt_runnable_time", "RenderThread Runnable", "检查同时间窗Top负载线程和RenderThread优先级，定位CPU竞争来源"),
    ("rt_sleep_time", "RenderThread Sleep", "检查RenderThread等待的同步、锁和生产者链路，定位最长等待点"),
    ("rt_interrupt_sleep_time", "RenderThread D状态", "检查RenderThread相关D状态caller和等待资源，定位内核阻塞来源"),
)


def _operation_key(row: Mapping[str, Any]) -> Tuple[Any, ...]:
    return tuple(row[name] for name in ("app_name", "test_scene_name", "test_scene_trial_id", "operation_ordinal"))


def _semantic_key(row: Mapping[str, Any]) -> Tuple[Any, ...]:
    return tuple(row[name] for name in ("app_name", "test_scene_name", "operation_ordinal"))


def _trial_key(row: Mapping[str, Any]) -> Tuple[Any, ...]:
    return tuple(row[name] for name in ("app_name", "test_scene_name", "test_scene_trial_id"))


def _frame_key(row: Mapping[str, Any]) -> Tuple[str, str]:
    return (str(row["trace_path_id"]), str(row["function_name"]))


def _median(values: Iterable[float]) -> float:
    values = [float(item) for item in values]
    return float(median(values)) if values else 0.0


def _quantile(values: Sequence[float], fraction: float) -> float:
    ordered = sorted(float(item) for item in values)
    if not ordered:
        return 0.0
    index = max(0, min(len(ordered) - 1, int(round((len(ordered) - 1) * fraction))))
    return ordered[index]


def _mad(values: Sequence[float]) -> float:
    center = _median(values)
    return _median(abs(float(item) - center) for item in values)


def _max_run(rows: Sequence[Mapping[str, Any]], predicate) -> Tuple[int, List[Mapping[str, Any]]]:
    best: List[Mapping[str, Any]] = []
    current: List[Mapping[str, Any]] = []
    for row in sorted(rows, key=lambda item: float(item["kernel_time"])):
        if predicate(row):
            current.append(row)
            if len(current) > len(best):
                best = list(current)
        else:
            current = []
    return len(best), best


class CrossScopeInsightMiner:
    """Run the four initial explainable algorithms without an LLM."""

    schema_version = "cross_scope_insight_result/0.1"

    def analyze(self, context: Mapping[str, Any], quality_result: Mapping[str, Any] = None) -> Dict[str, Any]:
        context = validate_cross_scope_input(context)
        quality_result = dict(quality_result or TestRunQualityGate().evaluate(context))
        self._trial_quality = {
            (item["app_name"], item["test_scene_name"], item["test_scene_trial_id"]): item.get("status", "not_evaluated")
            for item in quality_result.get("trials", [])
        }
        included_trials = {
            (item["app_name"], item["test_scene_name"], item["test_scene_trial_id"])
            for item in quality_result.get("trials", []) if item.get("included_in_formal_statistics")
        }
        target_frames = self._by_operation(context["target"]["frames"])
        baseline_frames = self._by_operation(context["baseline"]["frames"])
        self._target_jank_context = {
            _frame_key(row): self._decode_context(row.get("perfsage_context"))
            for row in context["target"]["jank_frames"] if row.get("perfsage_context") is not None
        }
        target_jank = {_frame_key(row) for row in context["target"]["jank_frames"]}
        baseline_jank = {_frame_key(row) for row in context["baseline"]["jank_frames"]}
        pairs = [
            (key, target_frames[key], baseline_frames[key])
            for key in sorted(set(target_frames) & set(baseline_frames), key=str)
            if key[:3] in included_trials
        ]
        insights = []
        insights.extend(self._paired_regression(pairs, target_jank, baseline_jank, quality_result))
        insights.extend(self._robust_outliers(pairs, target_jank, quality_result))
        insights.extend(self._sequence_breaks(pairs, target_jank, baseline_jank, quality_result))
        insights.extend(self._gpu_submission_lift(pairs, target_jank, quality_result))
        for insight in insights:
            validate_insight_card(insight)
            validate_oss_fact_request(insight["next_evidence_request"])
        return {
            "schema_version": self.schema_version,
            "quality_gate": quality_result,
            "thresholds": {
                "frame_budget_ms": FRAME_BUDGET_MS,
                "practical_delta_ms": PRACTICAL_DELTA_MS,
                "robust_z_threshold": ROBUST_Z_THRESHOLD,
                "min_outlier_samples": MIN_OUTLIER_SAMPLES,
                "min_signal_support": MIN_SIGNAL_SUPPORT,
                "min_signal_cohort": MIN_SIGNAL_COHORT,
                "min_signal_lift": MIN_SIGNAL_LIFT,
                "min_signal_risk_delta": MIN_SIGNAL_RISK_DELTA,
                "min_sequence_length": MIN_SEQUENCE_LENGTH,
            },
            "insights": insights,
            "diagnostics": {
                "eligible_operation_pair_count": len(pairs),
                "insight_count": len(insights),
                "model_calls": 0,
            },
        }

    @staticmethod
    def _by_operation(rows: Iterable[Mapping[str, Any]]) -> Dict[Tuple[Any, ...], List[Mapping[str, Any]]]:
        result: Dict[Tuple[Any, ...], List[Mapping[str, Any]]] = defaultdict(list)
        for row in rows:
            result[_operation_key(row)].append(row)
        return result

    def _paired_regression(self, pairs, target_jank, baseline_jank, quality) -> List[Dict[str, Any]]:
        by_semantic: Dict[Tuple[Any, ...], List[Dict[str, Any]]] = defaultdict(list)
        for key, target, baseline in pairs:
            if not target or not baseline:
                continue
            target_median = _median(row["function_cost"] for row in target)
            baseline_median = _median(row["function_cost"] for row in baseline)
            by_semantic[_semantic_key(target[0])].append({
                "key": key, "target": target, "baseline": baseline,
                "delta_ms": target_median - baseline_median,
                "jank_delta": sum(_frame_key(row) in target_jank for row in target) - sum(_frame_key(row) in baseline_jank for row in baseline),
            })
        result = []
        for semantic, trials in by_semantic.items():
            regressed = [item for item in trials if item["delta_ms"] > PRACTICAL_DELTA_MS]
            improved = [item for item in trials if item["delta_ms"] < -PRACTICAL_DELTA_MS]
            if len(trials) >= 2 and len(regressed) >= 2 and not improved:
                pattern = "repeated_regression"
            elif len(trials) >= 2 and (regressed or improved):
                pattern = "mixed_regression_observation"
            elif len(trials) == 1 and regressed:
                pattern = "single_trial_observation"
            else:
                continue
            exemplar = max(trials, key=lambda item: item["delta_ms"])["target"]
            operation_name = str(exemplar[0].get("atom_scene_operation") or "未命名操作")
            object_name = "%s「%s」第%s步“%s”" % (semantic[0], semantic[1], semantic[2], operation_name)
            typical_delta = _median(item["delta_ms"] for item in trials)
            if pattern == "repeated_regression":
                title = "%s在%d/%d次测试中都劣化" % (object_name, len(regressed), len(trials))
            elif pattern == "mixed_regression_observation":
                title = "%s有%d/%d次劣化，但存在%d次优化" % (object_name, len(regressed), len(trials), len(improved))
            else:
                title = "%s本次比基线劣化%.3fms" % (object_name, typical_delta)
            target_rows = [row for item in trials for row in item["target"]]
            baseline_rows = [row for item in trials for row in item["baseline"]]
            result.append(self._insight(
                algorithm="paired_regression", scope="operation", unit="paired operation trial", title=title,
                evidence="目标相对基线典型增加%.3fms；丢帧净增%d帧；%d次可比测试中%d次劣化、%d次优化。" % (typical_delta, sum(item["jank_delta"] for item in trials), len(trials), len(regressed), len(improved)),
                effect={"pattern_type": pattern, "median_delta_ms": round(typical_delta, 4), "jank_delta": sum(item["jank_delta"] for item in trials)},
                sample={"paired_trial_count": len(trials), "regressed_trial_count": len(regressed), "improved_trial_count": len(improved)},
                quality=self._quality_for([item["key"] for item in trials]), affected=sum(max(0, item["jank_delta"]) for item in trials), exemplar=exemplar[0],
                drilldown={"app_name": semantic[0], "test_scene_name": semantic[1], "operation_ordinal": semantic[2]},
                request_reason=self._focused_request(exemplar[0], target_rows, baseline_rows, "目标版本", "基线版本"),
            ))
        return result

    def _robust_outliers(self, pairs, target_jank, quality) -> List[Dict[str, Any]]:
        grouped: Dict[Tuple[Any, ...], List[Mapping[str, Any]]] = defaultdict(list)
        for _, target, _ in pairs:
            if target:
                grouped[_semantic_key(target[0])].extend(target)
        result = []
        for semantic, frames in grouped.items():
            values = [float(row["function_cost"]) for row in frames]
            if len(values) < MIN_OUTLIER_SAMPLES:
                continue
            center, spread = _median(values), _mad(values)
            q1, q3 = _quantile(values, .25), _quantile(values, .75)
            iqr = q3 - q1
            for frame in frames:
                value = float(frame["function_cost"])
                if spread > 0:
                    score = .6745 * (value - center) / spread
                    abnormal = score > ROBUST_Z_THRESHOLD
                elif iqr > 0:
                    score = None
                    abnormal = value > q3 + 1.5 * iqr
                else:
                    score = None
                    abnormal = value - center >= PRACTICAL_DELTA_MS
                if not abnormal:
                    continue
                result.append(self._insight(
                    algorithm="robust_outlier", scope="frame", unit="comparable frame",
                    title="%s「%s」第%s步出现%.3fms异常帧，同组通常为%.3fms" % (semantic[0], semantic[1], semantic[2], value, center),
                    evidence="当前%.3fms，同组中位数%.3fms，MAD %.3fms%s。" % (value, center, spread, "，修正Z %.3f" % score if score is not None else ""),
                    effect={"function_cost_ms": value, "median_ms": center, "mad_ms": spread, "robust_z": round(score, 4) if score is not None else None},
                    sample={"comparable_frame_count": len(values)}, quality=self._quality_for([_operation_key(frame)]),
                    affected=1 if _frame_key(frame) in target_jank else 0, exemplar=frame,
                    drilldown={"app_name": semantic[0], "test_scene_name": semantic[1], "operation_ordinal": semantic[2], "trace_path_id": frame["trace_path_id"], "function_name": frame["function_name"]},
                    request_reason=self._focused_request(frame, [frame], [item for item in frames if item is not frame], "异常帧", "同组其余帧"),
                ))
        return result

    def _sequence_breaks(self, pairs, target_jank, baseline_jank, quality) -> List[Dict[str, Any]]:
        result = []
        for key, target, baseline in pairs:
            for signal, predicate, signal_name in (
                ("pipeline_overrun", lambda row: float(row["function_cost"]) > FRAME_BUDGET_MS, "超出16.67ms预算"),
                ("gpu_not_submitted", lambda row: not bool(row["is_display"]), "未送显"),
            ):
                target_length, target_run = _max_run(target, predicate)
                baseline_length, _ = _max_run(baseline, predicate)
                if target_length < MIN_SEQUENCE_LENGTH or target_length <= baseline_length:
                    continue
                exemplar = target_run[0]
                title = "%s「%s」第%s步连续%d帧%s，基线最长%d帧" % (key[0], key[1], key[3], target_length, signal_name, baseline_length)
                result.append(self._insight(
                    algorithm="sequence_break", scope="operation", unit="ordered frame sequence", title=title,
                    evidence="目标连续%d帧，基线最长连续%d帧；该规律不改变官方丢帧口径。" % (target_length, baseline_length),
                    effect={"signal": signal, "target_run_length": target_length, "baseline_run_length": baseline_length},
                    sample={"target_frame_count": len(target), "baseline_frame_count": len(baseline)}, quality=self._quality_for([key]),
                    affected=sum(_frame_key(row) in target_jank for row in target_run), exemplar=exemplar,
                    drilldown={"app_name": key[0], "test_scene_name": key[1], "test_scene_trial_id": key[2], "operation_ordinal": key[3]},
                    request_reason=self._focused_request(exemplar, target_run, baseline, "连续异常区段", "基线同操作"),
                ))
        return result

    def _gpu_submission_lift(self, pairs, target_jank, quality) -> List[Dict[str, Any]]:
        by_semantic: Dict[Tuple[Any, ...], List[Mapping[str, Any]]] = defaultdict(list)
        for _, target, _ in pairs:
            if target:
                by_semantic[_semantic_key(target[0])].extend(target)
        result = []
        for semantic, frames in by_semantic.items():
            signal = [row for row in frames if not bool(row["is_display"])]
            control = [row for row in frames if bool(row["is_display"])]
            if len(signal) < MIN_SIGNAL_SUPPORT or len(signal) < MIN_SIGNAL_COHORT or len(control) < MIN_SIGNAL_COHORT:
                continue
            signal_jank = sum(_frame_key(row) in target_jank for row in signal)
            control_jank = sum(_frame_key(row) in target_jank for row in control)
            signal_rate, control_rate = signal_jank / len(signal), control_jank / len(control)
            lift = signal_rate / control_rate if control_rate else None
            if lift is None or lift < MIN_SIGNAL_LIFT or signal_rate - control_rate < MIN_SIGNAL_RISK_DELTA:
                continue
            exemplar = max(signal, key=lambda row: float(row["function_cost"]))
            result.append(self._insight(
                algorithm="signal_lift", scope="operation", unit="target frame",
                title="%s「%s」第%s步未送显帧的丢帧风险是已送显帧的%.2f倍" % (semantic[0], semantic[1], semantic[2], lift),
                evidence="未送显帧丢帧率%.1f%%，已送显帧%.1f%%，Lift %.2f；仅表示关联。" % (100 * signal_rate, 100 * control_rate, lift),
                effect={"signal": "is_display=false", "support_count": len(signal), "control_count": len(control), "jank_rate_with_signal": round(signal_rate, 6), "jank_rate_without_signal": round(control_rate, 6), "lift": round(lift, 4)},
                sample={"frame_count": len(frames), "signal_count": len(signal), "control_count": len(control)}, quality=self._quality_for([_operation_key(row) for row in frames]),
                affected=signal_jank, exemplar=exemplar,
                drilldown={"app_name": semantic[0], "test_scene_name": semantic[1], "operation_ordinal": semantic[2]},
                request_reason=self._focused_request(exemplar, signal, control, "未送显帧", "已送显帧"),
            ))
        return result

    @staticmethod
    def _decode_context(value):
        if isinstance(value, Mapping):
            return value
        if isinstance(value, str):
            try:
                decoded = json.loads(value)
                return decoded if isinstance(decoded, Mapping) else {}
            except (TypeError, ValueError):
                return {}
        return {}

    def _advanced_fact_focus(self, exemplar) -> str:
        payload = self._target_jank_context.get(_frame_key(exemplar), {})
        causes = payload.get("root_causes") or []
        if not causes or not isinstance(causes[0], Mapping):
            return ""
        cause = causes[0]
        category = str(cause.get("perfsage_category") or "")
        context = cause.get("context") if isinstance(cause.get("context"), Mapping) else {}
        io_files = context.get("io_file") or []
        blockers = context.get("blocking_threads") or []
        functions = context.get("frame_func_info") or []
        loads = context.get("high_load_threads") or []
        if category == "io_blocking" and io_files and isinstance(io_files[0], Mapping):
            item = max(io_files, key=lambda value: float(value.get("count", 0) or 0))
            return "该帧已记录IO文件%s（%d次）；检查它为何在绘制关键路径同步访问，并对比基线访问次数" % (
                item.get("path", "未知文件"), int(item.get("count", 0) or 0),
            )
        if category in {"sleep_blocking", "priority_inversion", "lock_contention", "synchronous_binder"} and blockers and isinstance(blockers[0], Mapping):
            item = max(blockers, key=lambda value: float(value.get("cost", 0) or 0))
            details = ["线程%s累计阻塞%.3fms" % (item.get("thread_name", "未知线程"), float(item.get("cost", 0) or 0))]
            if item.get("caller"):
                details.append("caller=%s" % item["caller"])
            if item.get("waiting_lock"):
                details.append("等待锁=%s" % item["waiting_lock"])
            return "%s；沿主线程被阻塞函数%s核查该线程的持锁、同步调用和上游等待关系" % (
                "，".join(details), context.get("main_thread_blocked_function", "未知函数"),
            )
        if category in {"cpu_scheduling_delay", "compute_supply_shortage"} and loads and isinstance(loads[0], Mapping):
            item = max(loads, key=lambda value: float(value.get("cpu_load", 0) or 0))
            return "同窗口高负载线程%s等效大核运行%.3fms；核查它与绘制线程的CPU竞争及任务归属" % (
                item.get("thread_name", "未知线程"), float(item.get("cpu_load", 0) or 0),
            )
        if functions and isinstance(functions[0], Mapping):
            item = max(functions, key=lambda value: float(value.get("total_time", 0) or 0))
            return "函数%s累计耗时%.3fms、Running %.3fms；对比基线调用次数和累计耗时，定位其新增工作入口" % (
                item.get("function_name", "未知函数"), float(item.get("total_time", 0) or 0),
                float(item.get("running_time", 0) or 0),
            )
        return ""

    def _focused_request(self, exemplar, target_rows, reference_rows, target_label, reference_label) -> str:
        """Turn the strongest measured scheduling delta into an item-specific check."""
        operation = str(exemplar.get("atom_scene_operation") or "未命名操作")
        location = "%s「%s」第%s步“%s”" % (
            exemplar.get("app_name", "未知应用"), exemplar.get("test_scene_name", "未知用例"),
            exemplar.get("operation_ordinal", "?"), operation,
        )
        fact_focus = self._advanced_fact_focus(exemplar)
        candidates = []
        for field, label, action in SCHEDULING_METRICS:
            target_value = _median(row.get(field, 0.0) for row in target_rows)
            reference_value = _median(row.get(field, 0.0) for row in reference_rows)
            candidates.append((target_value - reference_value, label, action, target_value, reference_value))
        delta, label, action, target_value, reference_value = max(candidates, key=lambda item: item[0])
        if delta > 0:
            return (
                "%s的最大调度差异是%s：%s中位%.3fms，%s中位%.3fms，增加%.3fms。优先%s%s。"
                % (location, label, target_label, target_value, reference_label, reference_value, delta, action,
                   "；同时，" + fact_focus if fact_focus else "")
            )
        if fact_focus:
            return "%s：%s。" % (location, fact_focus)
        target_cost = _median(row.get("function_cost", 0.0) for row in target_rows)
        reference_cost = _median(row.get("function_cost", 0.0) for row in reference_rows)
        return (
            "%s的总耗时%s中位%.3fms、%s中位%.3fms，两组相差%.3fms；现有调度状态不能解释该差异，优先对比frame_func_info中仅在%s出现或累计耗时增幅最大的前三个函数。"
            % (location, target_label, target_cost, reference_label, reference_cost,
               abs(target_cost - reference_cost), target_label)
        )

    def _insight(self, algorithm, scope, unit, title, evidence, effect, sample, quality, affected, exemplar, drilldown, request_reason=None):
        fallback_request_reason = {
            "paired_regression": "对比目标与基线该操作的frame_func_info，按新增累计耗时排序，优先检查仅目标出现或增幅最大的前三个函数；命中IO、锁或Binder后转入对应专项建议。",
            "robust_outlier": "将该异常帧与同操作中位耗时附近的正常帧对比，定位异常帧独有或耗时突增最大的函数，并检查其调用次数是否异常。",
            "sequence_break": "对比连续异常区段、区段前后正常帧和基线同位置的frame_func_info，定位只在连续区段累计增长的函数或等待阶段。",
            "signal_lift": "分别汇总未送显帧与已送显帧的UI线程、RenderThread函数和调度状态，先定位未送显组独有或显著增长的提交前阻塞点。",
        }.get(algorithm, "对比目标和基线代表帧的函数累计耗时，定位可改变建议分支的真实责任入口。")
        request_reason = request_reason or fallback_request_reason
        request = {
            "request_id": "oss-%s-%s-%s" % (algorithm, exemplar["trace_path_id"], exemplar["function_name"]),
            "trace_path": str(exemplar["trace_path_id"]), "thread_id": exemplar["thread_id"],
            "start_time": float(exemplar["kernel_time"]),
            "end_time": float(exemplar["kernel_time"]) + max(1.0, float(exemplar["function_cost"]) * 1000.0),
            "fact_type": "function_aggregate",
            "filters": {"frame_function_name": str(exemplar["function_name"])},
            "requested_fields": ["function_name", "running_time", "total_time", "count"],
            "reason": request_reason,
            "decision_branches": [
                {"when": "存在可迁出关键路径的重复函数", "route": "direct"},
                {"when": "不存在可迁出的重复函数", "route": "conditional"},
            ],
        }
        return {
            "insight_id": "%s:%s:%s" % (algorithm, exemplar["trace_path_id"], exemplar["function_name"]),
            "algorithm": algorithm, "scope": scope, "statistical_unit": unit, "title": title,
            "evidence_summary": evidence, "effect": effect, "sample_size": sample,
            "coverage": {"target_extracted": True, "baseline_extracted": True},
            "uncertainty": ["当前结论是确定性统计关联，需按OSS请求补充机制事实后再给出代码级动作。"],
            "counterexamples": [], "data_quality": quality if isinstance(quality, str) else str(quality.get("overall_status", "not_evaluated")),
            "causal_claim": False, "mechanism_candidates": [], "recommendation_level": "oss_query",
            "recommendation": None, "expected_affected_frames": int(affected), "estimated_optimization_ms": None,
            "next_evidence_request": request, "source_references": [], "drilldown_keys": drilldown,
        }

    def _quality_for(self, operation_keys: Iterable[Tuple[Any, ...]]) -> str:
        statuses = {self._trial_quality.get(key[:3], "not_evaluated") for key in operation_keys}
        if "invalid" in statuses:
            return "invalid"
        if "suspect" in statuses:
            return "suspect"
        if statuses == {"valid"}:
            return "valid"
        return "not_evaluated"
