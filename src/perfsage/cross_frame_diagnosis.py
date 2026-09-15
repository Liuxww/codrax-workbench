"""Progressive, cross-frame-first diagnosis sidecar.

This module deliberately does not replace existing frame conclusions.  It
discovers repeatable sequence/tree facts, selectively asks the trace provider
for deep facts and reports auditable IssueCases without an LLM.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
import logging
from statistics import median
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .frame_alignment import MonotoneFrameAligner, STATE_FIELDS
from .progressive_facts import ProgressiveFactError, call_tree_features, wakeup_tree_features
from .trace_context import TraceQuery, TraceQueryResult, execute_deduplicated_batch


LOGGER = logging.getLogger("perfsage.pipeline")
OPERATION_KEYS = ("app_name", "test_scene_name", "test_scene_trial_id", "operation_ordinal")


def _stable_id(prefix: str, value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return "%s_%s" % (prefix, hashlib.sha256(raw).hexdigest()[:16])


def _key(row: Mapping[str, Any]) -> Tuple[Any, ...]:
    return tuple(row.get(name) for name in OPERATION_KEYS)


def _frame_key(row: Mapping[str, Any]) -> str:
    return "%s::%s" % (row.get("trace_path_id", ""), row.get("function_name", ""))


def _group_frames(frames: Sequence[Mapping[str, Any]]) -> Dict[Tuple[Any, ...], List[Mapping[str, Any]]]:
    grouped: Dict[Tuple[Any, ...], List[Mapping[str, Any]]] = defaultdict(list)
    for row in frames:
        grouped[_key(row)].append(row)
    for rows in grouped.values():
        rows.sort(key=lambda row: _float(row, "kernel_time"))
    return grouped


def _float(row: Mapping[str, Any], key: str) -> float:
    try:
        return float(row.get(key) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _chunks(values: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    for start in range(0, len(values), size):
        yield values[start:start + size]


def _records(value: Any) -> List[Dict[str, Any]]:
    if hasattr(value, "to_dict"):
        value = value.to_dict("records")
    return [dict(row) for row in (value or [])]


def _root_causes(row: Mapping[str, Any]) -> List[Dict[str, Any]]:
    context = row.get("perfsage_context") or {}
    if isinstance(context, str):
        try:
            context = json.loads(context)
        except json.JSONDecodeError:
            context = {}
    if not isinstance(context, Mapping):
        return []
    output = []
    for item in context.get("root_causes", []):
        if isinstance(item, Mapping) and item.get("cause"):
            output.append({"cause": str(item["cause"]),
                           "category": str(item.get("perfsage_category") or ""),
                           "source": str(item.get("source") or "")})
    return output


class ProgressiveCrossFrameAnalyzer:
    """Deterministic one-test-case analyzer suitable for batched execution."""

    schema_version = "progressive_cross_frame_result/0.1"

    def __init__(self, trace_provider: Any = None, query_batch_size: int = 64,
                 history_analyzer: Any = None) -> None:
        self.trace_provider = trace_provider
        self.query_batch_size = max(1, int(query_batch_size))
        self.aligner = MonotoneFrameAligner()
        self.history_analyzer = history_analyzer

    def analyze(self, context: Mapping[str, Any]) -> Dict[str, Any]:
        LOGGER.info(json.dumps({"stage": "progressive_cross_frame", "status": "started"},
                               ensure_ascii=False, sort_keys=True))
        target = context.get("target") or {}
        baseline = context.get("baseline") or {}
        target_frames = _records(target.get("frames", []))
        baseline_frames = _records(baseline.get("frames", []))
        target_jank = _records(target.get("jank_frames", []))
        baseline_jank = _records(baseline.get("jank_frames", []))
        target_jank_keys = {_frame_key(row) for row in target_jank}
        baseline_jank_keys = {_frame_key(row) for row in baseline_jank}
        target_by_key = {_frame_key(row): row for row in target_frames}
        baseline_by_key = {_frame_key(row): row for row in baseline_frames}

        alignments = self._align_operations(
            target_frames, baseline_frames,
            _records(target.get("events", [])), _records(baseline.get("events", [])),
        )
        match_by_target: Dict[str, Dict[str, Any]] = {}
        for bundle in alignments:
            for match in bundle["alignment"]["matches"]:
                match_by_target[match["target_frame_key"]] = match

        lightweight = self._lightweight_cases(
            target_jank, target_by_key, baseline_by_key, match_by_target, baseline_jank_keys
        )
        structural = self._structural_cases(
            target_frames, baseline_frames,
            _records(target.get("events", [])), _records(baseline.get("events", [])),
            target_jank_keys,
        )
        deep, diagnostics = self._deep_cases(
            target_jank, target_by_key, baseline_by_key, match_by_target
        )
        history = self.history_analyzer.analyze(context) if self.history_analyzer is not None else {
            "issue_cases": [], "diagnostics": {"status": "not_configured"}
        }
        cases = self._merge_cases(
            lightweight + structural + deep + list(history.get("issue_cases", []))
        )
        explained_keys = {
            key for item in cases for key in (item.get("impact") or {}).get("affected_frame_keys", [])
            if key in target_jank_keys
        }
        unresolved_keys = sorted(target_jank_keys - explained_keys)
        result = {
            "schema_version": self.schema_version,
            "mode": "sidecar",
            "alignments": alignments,
            "issue_cases": cases,
            "summary": {
                "target_frame_count": len(target_frames),
                "baseline_frame_count": len(baseline_frames),
                "target_jank_count": len(target_jank),
                "aligned_target_jank_count": sum(key in match_by_target for key in target_jank_keys),
                "issue_case_count": len(cases),
                "confirmed_count": sum(item["status"] == "confirmed" for item in cases),
                "suspected_count": sum(item["status"] == "suspected" for item in cases),
                "observation_count": sum(item["status"] == "observation" for item in cases),
                "explained_jank_count": len(explained_keys),
                "unresolved_jank_count": len(unresolved_keys),
                "explained_jank_ratio": round(
                    len(explained_keys) / max(1, len(target_jank_keys)) * 100.0, 2
                ),
            },
            "diagnostics": {
                **diagnostics,
                "history": history.get("diagnostics", {}),
                "unresolved_frame_keys": unresolved_keys,
            },
        }
        LOGGER.info(json.dumps({"stage": "progressive_cross_frame", "status": "completed",
                                **result["summary"]}, ensure_ascii=False, sort_keys=True))
        return result

    @staticmethod
    def _annotate_lifecycle(frames: Sequence[Mapping[str, Any]],
                            events: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        lifecycle = {"start", "resume", "pause", "stop"}
        events_by_operation: Dict[Tuple[Any, ...], List[Mapping[str, Any]]] = defaultdict(list)
        for event in events:
            if str(event.get("status") or "").lower() in lifecycle | {"input"}:
                events_by_operation[_key(event)].append(event)
        result = []
        for operation_key, rows in _group_frames(frames).items():
            ordered_events = sorted(events_by_operation.get(operation_key, []),
                                    key=lambda item: _float(item, "timestamp"))
            counts = Counter()
            anchors = []
            interaction_anchors = []
            for event in ordered_events:
                status = str(event.get("status") or "").lower()
                counts[status] += 1
                if status in lifecycle:
                    anchors.append((_float(event, "timestamp"), (status, counts[status])))
                elif status == "input":
                    interaction_kind = str(
                        event.get("type") or event.get("event_type") or "input"
                    ).lower()
                    interaction_anchors.append(
                        (_float(event, "timestamp"),
                         (interaction_kind, counts[status]),
                         max(0.0, _float(event, "end_timestamp") - _float(event, "timestamp")))
                    )
            for row in rows:
                item = dict(row)
                timestamp = _float(row, "kernel_time")
                preceding = [anchor for event_time, anchor in anchors if event_time <= timestamp]
                if preceding:
                    item["_lifecycle_anchor"] = preceding[-1]
                preceding_inputs = [(event_time, anchor, duration) for event_time, anchor, duration
                                    in interaction_anchors if event_time <= timestamp]
                if preceding_inputs:
                    event_time, anchor, duration = preceding_inputs[-1]
                    item["_interaction_anchor"] = anchor
                    item["_interaction_offset_us"] = timestamp - event_time
                    item["_interaction_duration_us"] = duration
                result.append(item)
        return result

    def _align_operations(self, target_frames: Sequence[Mapping[str, Any]],
                          baseline_frames: Sequence[Mapping[str, Any]],
                          target_events: Sequence[Mapping[str, Any]] = (),
                          baseline_events: Sequence[Mapping[str, Any]] = ()) -> List[Dict[str, Any]]:
        target_frames = self._annotate_lifecycle(target_frames, target_events)
        baseline_frames = self._annotate_lifecycle(baseline_frames, baseline_events)
        grouped_target: Dict[Tuple[Any, ...], List[Mapping[str, Any]]] = defaultdict(list)
        grouped_baseline: Dict[Tuple[Any, ...], List[Mapping[str, Any]]] = defaultdict(list)
        for row in target_frames:
            grouped_target[_key(row)].append(row)
        for row in baseline_frames:
            grouped_baseline[_key(row)].append(row)
        output = []
        for operation_key in sorted(set(grouped_target) & set(grouped_baseline), key=str):
            output.append({"operation_key": list(operation_key), "alignment": self.aligner.align(
                grouped_target[operation_key], grouped_baseline[operation_key]
            )})
        return output

    def _structural_cases(
        self,
        target_frames: Sequence[Mapping[str, Any]],
        baseline_frames: Sequence[Mapping[str, Any]],
        target_events: Sequence[Mapping[str, Any]],
        baseline_events: Sequence[Mapping[str, Any]],
        target_jank_keys: set,
    ) -> List[Dict[str, Any]]:
        """Find low-cost process/lifecycle changes before asking for deep facts."""
        output: List[Dict[str, Any]] = []
        target_groups = _group_frames(target_frames)
        baseline_groups = _group_frames(baseline_frames)

        def lifecycle_sequences(events):
            grouped = defaultdict(list)
            for row in events:
                status = str(row.get("status") or "").lower()
                if status in {"start", "resume", "pause", "stop"}:
                    grouped[_key(row)].append(row)
            return {
                key: [str(row.get("status") or "").lower() for row in
                      sorted(rows, key=lambda item: _float(item, "timestamp"))]
                for key, rows in grouped.items()
            }

        target_lifecycle = lifecycle_sequences(target_events)
        baseline_lifecycle = lifecycle_sequences(baseline_events)
        for operation_key in sorted(set(target_groups) & set(baseline_groups), key=str):
            target_rows = target_groups[operation_key]
            baseline_rows = baseline_groups[operation_key]
            affected = [_frame_key(row) for row in target_rows if _frame_key(row) in target_jank_keys]
            if not affected:
                continue
            app, scene, trial, ordinal = operation_key
            operation_name = target_rows[0].get("atom_scene_operation")
            scope = {"app_name": app, "test_scene_name": scene,
                     "operation_ordinal": ordinal, "atom_scene_operation": operation_name}

            target_sequence = target_lifecycle.get(operation_key, [])
            baseline_sequence = baseline_lifecycle.get(operation_key, [])
            if target_sequence != baseline_sequence and (target_sequence or baseline_sequence):
                output.append(self._case(
                    ["lifecycle_shape_change", list(operation_key), target_sequence, baseline_sequence],
                    "lifecycle_shape_change", "%s 的生命周期执行顺序发生变化" % operation_name,
                    "suspected", False, scope, affected, [str(trial)], [], 0,
                    "目标执行顺序为 %s，基线为 %s。" %
                    (" → ".join(target_sequence) or "无生命周期事件",
                     " → ".join(baseline_sequence) or "无生命周期事件"),
                    "变化与该操作中的 %d 个丢帧处于同一执行批次，但尚不能单独证明因果。" % len(affected),
                    "先核对新增或缺失的生命周期回调是否触发重复初始化、资源重建或额外绘制；确认后将一次性准备移出重复回调。",
                    {"target_sequence": target_sequence, "baseline_sequence": baseline_sequence},
                ))

        # Thread identity must be observed across the application's ordered
        # operations. A single operation row legitimately has one main-thread
        # id, while a restart becomes visible at an operation boundary.
        def identity_groups(frames):
            grouped = defaultdict(list)
            for row in frames:
                grouped[(row.get("app_name"), row.get("test_scene_name"),
                         row.get("test_scene_trial_id"))].append(row)
            return grouped

        def identity_transitions(rows):
            ordered = sorted(rows, key=lambda row: (
                _float(row, "operation_ordinal"), _float(row, "kernel_time")
            ))
            ids = []
            for row in ordered:
                value = row.get("thread_id")
                if value is not None and (not ids or ids[-1] != str(value)):
                    ids.append(str(value))
            return max(0, len(ids) - 1), ids

        target_identity = identity_groups(target_frames)
        baseline_identity = identity_groups(baseline_frames)
        for group_key in sorted(set(target_identity) & set(baseline_identity), key=str):
            target_restarts, target_ids = identity_transitions(target_identity[group_key])
            baseline_restarts, baseline_ids = identity_transitions(baseline_identity[group_key])
            if target_restarts <= baseline_restarts:
                continue
            app, scene, trial = group_key
            affected = [_frame_key(row) for row in target_identity[group_key]
                        if _frame_key(row) in target_jank_keys]
            if not affected:
                continue
            scope = {"app_name": app, "test_scene_name": scene}
            output.append(self._case(
                ["main_thread_identity_change", list(group_key), target_restarts, baseline_restarts],
                "main_thread_identity_change", "%s 中应用主线程重新创建次数增加" % scene,
                "suspected", False, scope, affected, [str(trial)], [], 0,
                "目标用例内主线程ID变化 %d 次，基线变化 %d 次。" %
                (target_restarts, baseline_restarts),
                "主线程身份变化与该用例中的 %d 个丢帧同批出现，符合进程重启或冷启动样式，但需结合进程事实复核。" % len(affected),
                "检查该应用在目标版本中是否被异常回收或重启；优先核对进程保活、崩溃/杀进程记录和重复冷启动初始化。",
                {"target_thread_ids": target_ids, "baseline_thread_ids": baseline_ids,
                 "target_restart_count": target_restarts,
                 "baseline_restart_count": baseline_restarts},
            ))
        return output

    def _lightweight_cases(
        self, target_jank: Sequence[Mapping[str, Any]],
        target_by_key: Mapping[str, Mapping[str, Any]], baseline_by_key: Mapping[str, Mapping[str, Any]],
        match_by_target: Mapping[str, Mapping[str, Any]], baseline_jank_keys: set,
    ) -> List[Dict[str, Any]]:
        raw: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
        for jank in target_jank:
            key = _frame_key(jank)
            frame = target_by_key.get(key, jank)
            match = match_by_target.get(key)
            baseline = baseline_by_key.get(match["baseline_frame_key"]) if match else None
            trial = frame.get("test_scene_trial_id")
            scope = {
                "app_name": frame.get("app_name"), "test_scene_name": frame.get("test_scene_name"),
                "operation_ordinal": frame.get("operation_ordinal"),
                "atom_scene_operation": frame.get("atom_scene_operation"),
            }
            if baseline:
                delta = _float(frame, "function_cost") - _float(baseline, "function_cost")
                if delta >= 1.0:
                    signature = ("frame_duration_shift",) + tuple(scope.values())
                    self._add_observation(raw, signature, scope, key, trial, delta,
                                          "匹配帧绘制时长增加 %.2f ms" % delta,
                                          "先查看共同出现的调用路径、等待链或调度状态变化，定位时长增加的责任阶段",
                                          matched_baseline=match["baseline_frame_key"])
                if frame.get("is_display") is False and baseline.get("is_display") is True:
                    signature = ("display_loss",) + tuple(scope.values())
                    self._add_observation(raw, signature, scope, key, trial, 1.0,
                                          "目标帧未送显，而匹配基线帧已送显",
                                          "检查该操作中帧提交条件、取消路径和生命周期变化",
                                          matched_baseline=match["baseline_frame_key"])
                for field in STATE_FIELDS:
                    difference = _float(frame, field) - _float(baseline, field)
                    threshold = max(1.0, abs(_float(baseline, field)) * 0.5)
                    if difference < threshold:
                        continue
                    signature = ("scheduler_shift", field) + tuple(scope.values())
                    self._add_observation(raw, signature, scope, key, trial, difference,
                                          "%s 比匹配基线增加 %.2f ms" % (field, difference),
                                          "优先检查与该调度状态增加同时出现的责任函数或依赖线程",
                                          matched_baseline=match["baseline_frame_key"], metric=field)
            else:
                signature = ("unmatched_jank_sequence",) + tuple(scope.values())
                self._add_observation(raw, signature, scope, key, trial, _float(frame, "function_cost"),
                                      "目标丢帧在基线序列中没有可靠对应帧",
                                      "检查该操作是否新增绘制阶段、生命周期路径或额外帧提交",
                                      matched_baseline=None)

            for cause in _root_causes(jank):
                signature = ("existing_cause", cause["cause"]) + tuple(scope.values())
                self._add_observation(raw, signature, scope, key, trial,
                                      _float(frame, "function_cost"),
                                      "已有确定性结论在该操作的多个帧中重复出现：%s" % cause["cause"],
                                      "按该根因的帧集合检查共同责任入口，并以全量命中帧验证修改范围",
                                      matched_baseline=match["baseline_frame_key"] if match else None,
                                      cause=cause)
        return [self._finalize_lightweight(item) for item in raw.values()]

    @staticmethod
    def _add_observation(storage: Dict[Tuple[Any, ...], Dict[str, Any]], signature: Tuple[Any, ...],
                         scope: Mapping[str, Any], frame_key: str, trial: Any, magnitude: float,
                         fact: str, action: str, **extra: Any) -> None:
        item = storage.setdefault(signature, {
            "kind": signature[0], "signature_parts": list(signature), "scope": dict(scope),
            "frame_keys": [], "trial_ids": set(), "magnitudes": [], "facts": [],
            "baseline_frame_keys": [], "action": action, "extra": [],
        })
        if frame_key not in item["frame_keys"]:
            item["frame_keys"].append(frame_key)
        item["trial_ids"].add(str(trial))
        item["magnitudes"].append(float(magnitude))
        if fact not in item["facts"] and len(item["facts"]) < 3:
            item["facts"].append(fact)
        baseline_key = extra.get("matched_baseline")
        if baseline_key and baseline_key not in item["baseline_frame_keys"]:
            item["baseline_frame_keys"].append(baseline_key)
        item["extra"].append(extra)

    def _finalize_lightweight(self, item: Mapping[str, Any]) -> Dict[str, Any]:
        kind = item["kind"]
        affected = len(item["frame_keys"])
        trials = len(item["trial_ids"])
        has_baseline = bool(item["baseline_frame_keys"])
        cause = next((extra.get("cause") for extra in item["extra"] if extra.get("cause")), None)
        if cause:
            title = cause["cause"]
            status = "confirmed"
            causal = True
        else:
            labels = {
                "frame_duration_shift": "匹配帧绘制耗时集中增加",
                "display_loss": "匹配帧出现未送显变化",
                "scheduler_shift": "%s 调度时长集中增加" %
                                   next((extra.get("metric") for extra in item["extra"] if extra.get("metric")), "线程"),
                "unmatched_jank_sequence": "目标版本出现基线不存在的丢帧序列",
            }
            title = labels.get(kind, "跨帧异常规律")
            status = "suspected" if has_baseline or affected >= 2 else "observation"
            causal = False
        return self._case(
            item["signature_parts"], kind, title, status, causal, item["scope"], item["frame_keys"],
            sorted(item["trial_ids"]), item["baseline_frame_keys"], 0,
            "；".join(item["facts"]),
            "该现象影响 %d 个目标丢帧，覆盖 %d 个执行批次%s。" %
            (affected, trials, "，存在匹配基线证据" if has_baseline else ""),
            item["action"],
            {"median_magnitude": median(item["magnitudes"]) if item["magnitudes"] else None},
        )

    def _deep_cases(
        self, target_jank: Sequence[Mapping[str, Any]], target_by_key: Mapping[str, Mapping[str, Any]],
        baseline_by_key: Mapping[str, Mapping[str, Any]], match_by_target: Mapping[str, Mapping[str, Any]],
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        if self.trace_provider is None:
            return [], {"trace_provider_status": "not_configured", "query_count": 0}
        capabilities = set(self.trace_provider.capabilities())
        fact_types = [name for name in ("frame_call_tree", "frame_wakeup_tree") if name in capabilities]
        if not fact_types:
            return [], {"trace_provider_status": "unsupported", "query_count": 0}
        queries: List[TraceQuery] = []
        query_meta: Dict[str, Dict[str, Any]] = {}
        requested = set()
        for jank in target_jank:
            target_key = _frame_key(jank)
            target_frame = target_by_key.get(target_key, jank)
            entries = [("target", target_key, target_frame)]
            match = match_by_target.get(target_key)
            if match and match.get("quality") == "high":
                baseline_key = match["baseline_frame_key"]
                if baseline_key in baseline_by_key:
                    entries.append(("baseline", baseline_key, baseline_by_key[baseline_key]))
            for side, frame_key, frame in entries:
                for fact_type in fact_types:
                    dedupe = (side, frame_key, fact_type)
                    if dedupe in requested:
                        continue
                    requested.add(dedupe)
                    query_id = _stable_id("trace", dedupe)
                    start = _float(frame, "kernel_time")
                    query = TraceQuery(
                        query_id=query_id,
                        frame_key={"trace_path_id": str(frame.get("trace_path_id") or ""),
                                   "function_name": str(frame.get("function_name") or "")},
                        fact_type=fact_type, operation="traverse", side=side,
                        parameters={"start_time_us": start,
                                    "end_time_us": start + _float(frame, "function_cost") * 1000.0,
                                    "thread_roles": ["main", "render_thread"],
                                    "min_duration_us": 100.0},
                    )
                    queries.append(query)
                    query_meta[query_id] = {"side": side, "frame_key": frame_key,
                                            "fact_type": fact_type,
                                            "trial_id": str(frame.get("test_scene_trial_id")),
                                            "scope": {"app_name": frame.get("app_name"),
                                                      "test_scene_name": frame.get("test_scene_name"),
                                                      "operation_ordinal": frame.get("operation_ordinal"),
                                                      "atom_scene_operation": frame.get("atom_scene_operation")}}
        results: List[TraceQueryResult] = []
        for batch_index, batch in enumerate(_chunks(queries, self.query_batch_size), 1):
            LOGGER.info(json.dumps({"stage": "progressive_trace_query", "status": "running",
                                    "batch_index": batch_index, "query_count": len(batch)},
                                   ensure_ascii=False, sort_keys=True))
            results.extend(execute_deduplicated_batch(self.trace_provider, batch))
        features: Dict[Tuple[str, str, str], List[Dict[str, Any]]] = {}
        status_counts = Counter()
        errors = []
        for result in results:
            meta = query_meta[result.query_id]
            status_counts[result.status] += 1
            if result.status != "available":
                continue
            try:
                payload = result.facts[0]
                extracted = (call_tree_features(payload) if meta["fact_type"] == "frame_call_tree"
                             else wakeup_tree_features(payload))
                features[(meta["side"], meta["frame_key"], meta["fact_type"])] = extracted
            except (ProgressiveFactError, IndexError) as exc:
                status_counts["invalid"] += 1
                errors.append({"query_id": result.query_id,
                               "diagnostic": exc.diagnostic() if isinstance(exc, ProgressiveFactError)
                               else {"reason_code": "TRACE_FACT_EMPTY"}})
        return self._mine_deep_patterns(target_jank, match_by_target, features, query_meta, results), {
            "trace_provider_status": "completed", "query_count": len(queries),
            "status_counts": dict(status_counts), "errors": errors[:10],
        }

    def _mine_deep_patterns(
        self, target_jank: Sequence[Mapping[str, Any]], match_by_target: Mapping[str, Mapping[str, Any]],
        features: Mapping[Tuple[str, str, str], Sequence[Mapping[str, Any]]],
        query_meta: Mapping[str, Mapping[str, Any]], results: Sequence[TraceQueryResult],
    ) -> List[Dict[str, Any]]:
        status_by_key = {(query_meta[item.query_id]["side"], query_meta[item.query_id]["frame_key"],
                          query_meta[item.query_id]["fact_type"]): item.status for item in results}
        target_meta = {_frame_key(row): row for row in target_jank}
        candidates: Dict[Tuple[str, str, Tuple[Any, ...]], Dict[str, Any]] = {}
        for target_key, frame in target_meta.items():
            match = match_by_target.get(target_key)
            baseline_key = match.get("baseline_frame_key") if match and match.get("quality") == "high" else None
            for fact_type in ("frame_call_tree", "frame_wakeup_tree"):
                target_features = features.get(("target", target_key, fact_type))
                if target_features is None:
                    continue
                baseline_features = features.get(("baseline", baseline_key, fact_type), []) if baseline_key else []
                if fact_type == "frame_call_tree":
                    base_map = {(item["thread_role"], tuple(item["path"])): item for item in baseline_features}
                    for feature in target_features:
                        if len(feature.get("path", [])) < 2:
                            continue
                        if feature["total_duration_us"] < 100:
                            continue
                        signature = (feature["thread_role"], tuple(feature["path"]))
                        base = base_map.get(signature)
                        delta = feature["total_duration_us"] - (base["total_duration_us"] if base else 0)
                        if delta < 100:
                            continue
                        self._add_deep(candidates, fact_type, signature, frame, target_key, baseline_key,
                                       delta, feature, base)
                else:
                    base_map = {(item["blocked_thread"], item["dependency_thread"]): item
                                for item in baseline_features}
                    for feature in target_features:
                        if feature.get("blocked_thread") == "<frame_root>":
                            continue
                        if feature["dependency_duration_us"] < 100:
                            continue
                        signature = (feature["blocked_thread"], feature["dependency_thread"])
                        base = base_map.get(signature)
                        delta = feature["dependency_duration_us"] - (base["dependency_duration_us"] if base else 0)
                        if delta < 100:
                            continue
                        self._add_deep(candidates, fact_type, signature, frame, target_key, baseline_key,
                                       delta, feature, base)
        output = []
        for (fact_type, _signature_text, scope_key), item in candidates.items():
            total_jank_keys = [
                frame_key for frame_key, frame in target_meta.items()
                if tuple((frame.get("app_name"), frame.get("test_scene_name"),
                          frame.get("operation_ordinal"), frame.get("atom_scene_operation"))) == scope_key
            ]
            required_statuses = [status_by_key.get(("target", key, fact_type), "not_extracted")
                                 for key in total_jank_keys]
            unknown = sum(status not in {"available", "empty"} for status in required_statuses)
            affected = len(item["frame_keys"])
            trials = sorted(item["trial_ids"])
            has_baseline = bool(item["baseline_frame_keys"])
            if fact_type == "frame_call_tree":
                thread_role, call_path = item["signature"]
                title = "%s 中 %s 调用路径集中增加" % (thread_role, call_path[-1])
                what = "目标丢帧中调用路径“%s”累计耗时相对匹配基线增加。" % " → ".join(call_path)
                action = "从“%s”的真实业务入口检查该路径为何进入绘制关键窗口，并优先移除重复计算或将准备工作前移。" % call_path[-1]
            else:
                blocked, dependency = item["signature"]
                dominant = Counter()
                for feature in item["features"]:
                    dominant.update(feature.get("scheduler_state_us", {}))
                state = dominant.most_common(1)[0][0] if dominant else "等待"
                title = "%s 对 %s 的依赖在丢帧中集中出现" % (blocked, dependency)
                what = "目标丢帧中“%s → %s”依赖累计增加，依赖线程主要处于 %s 状态。" % (blocked, dependency, state)
                action = "检查 %s 线程进入该依赖前的任务提交点；若依赖为必需工作，缩短其 %s 阶段或移出帧内同步等待。" % (dependency, state)
            status = "confirmed" if unknown == 0 and affected >= 2 else "suspected" if has_baseline or affected >= 2 else "observation"
            exact = unknown == 0
            why = "在 %d 个目标丢帧、%d 个执行批次中命中%s。" % (
                affected, len(trials), "，且匹配基线未出现或明显更短" if has_baseline else ""
            )
            if unknown:
                why += "另有 %d 个丢帧因深度事实不可用而无法判断。" % unknown
            output.append(self._case(
                [fact_type, item["signature"], list(scope_key)], fact_type, title, status, False,
                item["scope"], item["frame_keys"], trials, item["baseline_frame_keys"], unknown,
                what, why, action,
                {"median_delta_us": median(item["deltas"]), "fact_type": fact_type,
                 "exact_impact": exact},
            ))
        return output

    @staticmethod
    def _add_deep(storage: Dict[Any, Dict[str, Any]], fact_type: str, signature: Tuple[Any, ...],
                  frame: Mapping[str, Any], target_key: str, baseline_key: Optional[str],
                  delta: float, feature: Mapping[str, Any], baseline_feature: Any) -> None:
        scope = {"app_name": frame.get("app_name"), "test_scene_name": frame.get("test_scene_name"),
                 "operation_ordinal": frame.get("operation_ordinal"),
                 "atom_scene_operation": frame.get("atom_scene_operation")}
        scope_key = tuple(scope.values())
        key = (fact_type, repr(signature), scope_key)
        item = storage.setdefault(key, {"signature": signature, "scope": scope,
                                        "frame_keys": [], "baseline_frame_keys": [],
                                        "trial_ids": set(), "deltas": [], "features": []})
        item["frame_keys"].append(target_key)
        if baseline_key:
            item["baseline_frame_keys"].append(baseline_key)
        item["trial_ids"].add(str(frame.get("test_scene_trial_id")))
        item["deltas"].append(float(delta))
        item["features"].append(dict(feature))

    @staticmethod
    def _case(signature: Any, kind: str, title: str, status: str, causal_claim: bool,
              scope: Mapping[str, Any], frame_keys: Sequence[str], trial_ids: Sequence[str],
              baseline_keys: Sequence[str], unknown: int, what: str, why: str, action: str,
              metrics: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "issue_case_id": _stable_id("case", signature), "kind": kind, "title": title,
            "status": status, "causal_claim": bool(causal_claim), "scope": dict(scope),
            "what": what, "why": why, "action": action,
            "signature": {"version": "0.1", "parts": signature},
            "impact": {
                "affected_jank_frames": len(set(frame_keys)),
                "affected_frame_keys": list(dict.fromkeys(frame_keys)),
                "matched_baseline_frame_keys": list(dict.fromkeys(baseline_keys)),
                "unknown_jank_frames": int(unknown), "exact": unknown == 0,
            },
            "reproduction": {
                "observed_trials": len(set(trial_ids)),
                "trial_ids": sorted(set(trial_ids)),
                "label": ("覆盖 1 个执行批次（仅一次执行，复现性未验证）"
                          if len(set(trial_ids)) == 1
                          else "覆盖 %d 个执行批次" % len(set(trial_ids))),
            },
            "metrics": dict(metrics),
        }

    @staticmethod
    def _merge_cases(cases: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        # Cases already carry scope in their signature.  Only exact duplicates
        # from overlapping detectors are removed here.
        by_id = {str(item["issue_case_id"]): dict(item) for item in cases}
        order = {"confirmed": 2, "suspected": 1, "observation": 0}
        return sorted(by_id.values(), key=lambda item: (
            -order.get(item["status"], 0),
            -int((item.get("impact") or {}).get("affected_jank_frames", 0)),
            item["title"], item["issue_case_id"],
        ))


def merge_progressive_results(results: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Merge test-case batches without confusing frames with independent trials."""
    cases = []
    alignments = []
    diagnostics = []
    summary = Counter()
    for result in results:
        cases.extend(result.get("issue_cases", []))
        alignments.extend(result.get("alignments", []))
        diagnostics.append(result.get("diagnostics", {}))
        for key, value in (result.get("summary") or {}).items():
            if isinstance(value, int):
                summary[key] += value
    merged = ProgressiveCrossFrameAnalyzer._merge_cases(cases)
    summary["issue_case_count"] = len(merged)
    summary["confirmed_count"] = sum(item["status"] == "confirmed" for item in merged)
    summary["suspected_count"] = sum(item["status"] == "suspected" for item in merged)
    summary["observation_count"] = sum(item["status"] == "observation" for item in merged)
    return {"schema_version": ProgressiveCrossFrameAnalyzer.schema_version,
            "mode": "sidecar", "alignments": alignments, "issue_cases": merged,
            "summary": dict(summary), "diagnostics": {"batches": diagnostics}}
