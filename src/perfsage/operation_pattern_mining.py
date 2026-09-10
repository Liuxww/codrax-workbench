"""Deterministic operation-level pattern mining for PerfSage.

The module intentionally accepts DataFrames *or* record lists without taking a
pandas dependency.  It never asks an LLM to decide jank identity, pairing, or
statistics.  Internal adapters own database/Trace access; this module owns the
portable analysis contract and all report-ready deterministic results.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from statistics import median
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


FRAME_BUDGET_MS = 16.6667
OPERATION_KEYS = (
    "app_name", "test_scene_name", "test_scene_trial_id", "operation_ordinal",
)
COMMON_FIELDS = OPERATION_KEYS + ("test_version", "test_date", "atom_scene_operation", "atom_scene_operate_id")
OPERATION_REQUIRED = COMMON_FIELDS + (
    "thread_id", "atom_scene_operate_begin_time", "atom_scene_duration",
    "current_page", "operation_type", "next_page",
)
FRAME_REQUIRED = COMMON_FIELDS + (
    "trace_path_id", "function_name", "thread_id", "kernel_time", "function_cost",
    "running_time", "runnable_time", "sleep_time", "interrupt_sleep_time", "io_cost",
    "rt_running_time", "rt_runnable_time", "rt_sleep_time", "rt_interrupt_sleep_time",
)
JANK_REQUIRED = COMMON_FIELDS + ("trace_path_id", "function_name")
EVENT_REQUIRED = COMMON_FIELDS + ("timestamp", "end_timestamp", "thread_name", "status")
TRACE_REQUIRED = ("test_version", "test_date", "trace_path_id", "trace_begin_time", "trace_duration")
CONTRACT_LOGGER = logging.getLogger("perfsage.pipeline")


def _contract_log(level: int, payload: Mapping[str, Any]) -> None:
    """Avoid Python's last-resort stderr handler during expected unit failures."""
    if CONTRACT_LOGGER.handlers:
        CONTRACT_LOGGER.log(level, json.dumps(dict(payload), ensure_ascii=False, sort_keys=True))


class OperationContractError(ValueError):
    """Raised before analysis when the caller's operation contract is invalid."""

    def __init__(self, message: str, *, reason_code: str = "OPERATION_CONTRACT_INVALID",
                 table: Optional[str] = None, fields: Iterable[str] = (),
                 invalid_count: int = 1, row_indexes: Iterable[int] = (),
                 remediation: str = "按 operation_context/0.1 契约修正真实来源数据后重试") -> None:
        super().__init__(message)
        self.reason_code = reason_code
        self.table = table
        self.fields = tuple(fields)
        self.invalid_count = int(invalid_count)
        self.row_indexes = tuple(row_indexes)[:5]
        self.remediation = remediation

    def diagnostic(self) -> Dict[str, Any]:
        """Return a safe, actionable diagnostic without business field values."""
        result: Dict[str, Any] = {
            "stage": "operation_contract_validation",
            "status": "failed",
            "reason_code": self.reason_code,
            "invalid_count": self.invalid_count,
            "remediation": self.remediation,
        }
        if self.table:
            result["table"] = self.table
        if self.fields:
            result["fields"] = list(self.fields)
        if self.row_indexes:
            result["row_indexes"] = list(self.row_indexes)
        return result


def _records(value: Any, name: str) -> List[Dict[str, Any]]:
    if hasattr(value, "to_dict"):
        value = value.to_dict("records")
    if not isinstance(value, list) or any(not isinstance(item, Mapping) for item in value):
        raise OperationContractError(
            "%s must be a DataFrame or list of record objects" % name,
            reason_code="TABLE_TYPE_INVALID", table=name,
            remediation="传入 pandas.DataFrame 或 list[dict]；不要传 JSON 字符串、None 或单个 dict",
        )
    return [dict(item) for item in value]


def _require(rows: Sequence[Mapping[str, Any]], fields: Iterable[str], name: str) -> None:
    if not rows:
        return
    missing = [field for field in fields if field not in rows[0]]
    if missing:
        raise OperationContractError(
            "%s missing required fields: %s" % (name, ", ".join(missing)),
            reason_code="REQUIRED_COLUMNS_MISSING", table=name, fields=missing,
            invalid_count=len(missing),
            remediation="在数据提供层补齐同名字段；不要填固定值、空串或复制其他字段",
        )
    invalid: Dict[str, List[int]] = defaultdict(list)
    for index, row in enumerate(rows):
        for field in fields:
            if field not in row or row[field] is None or (isinstance(row[field], str) and not row[field].strip()):
                invalid[field].append(index)
    if invalid:
        affected = sorted({index for indexes in invalid.values() for index in indexes})
        raise OperationContractError(
            "%s has missing or empty required values in fields: %s" % (name, ", ".join(sorted(invalid))),
            reason_code="REQUIRED_VALUES_MISSING", table=name, fields=sorted(invalid),
            invalid_count=len(affected), row_indexes=affected,
            remediation="回查这些行的真实来源；未提取与查询为空必须显式区分，不能用 None 通过契约",
        )


def _stable_id(prefix: str, parts: Iterable[Any]) -> str:
    raw = "\x1f".join(str(part) for part in parts).encode("utf-8")
    return "%s_%s" % (prefix, hashlib.sha256(raw).hexdigest()[:16])


def _key(row: Mapping[str, Any]) -> Tuple[Any, ...]:
    return tuple(row[name] for name in OPERATION_KEYS)


def _frame_key(row: Mapping[str, Any]) -> Tuple[str, str]:
    return (str(row["trace_path_id"]), str(row["function_name"]))


def _nearest_rank(values: Sequence[float], percentile: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(float(value) for value in values)
    position = max(0, math.ceil(percentile / 100 * len(ordered)) - 1)
    return ordered[position]


def _canonical_operation_type(value: Any) -> str:
    normalized = str(value).strip().lower()
    if any(token in normalized for token in ("unknown", "unmatched", "待调整")):
        return "semantic_extraction_failed"
    aliases = {
        "launch": "launch", "启动": "launch", "click": "click", "点击": "click",
        "swipe": "swipe", "滑动": "swipe", "back": "back", "返回": "back",
        "animation": "animation", "动画": "animation", "wait": "wait", "等待": "wait",
    }
    return aliases.get(normalized, "raw:" + normalized if normalized else "semantic_extraction_failed")


def _semantic_ok(operation: Mapping[str, Any]) -> bool:
    return all(
        str(operation.get(field, "")).strip()
        and not any(token in str(operation[field]).lower() for token in ("unknown", "unmatched", "待调整"))
        for field in ("current_page", "operation_type", "next_page")
    )


def _root_categories(row: Mapping[str, Any]) -> List[str]:
    """Best-effort read of final v2.1 categories without owning root-cause arbitration."""
    context = row.get("perfsage_context")
    if isinstance(context, str):
        try:
            context = json.loads(context)
        except json.JSONDecodeError:
            context = None
    if isinstance(context, Mapping):
        return [str(item.get("perfsage_category")) for item in context.get("root_causes", []) if item.get("perfsage_category")]
    return [str(row[name]) for name in ("perfsage_category_1", "perfsage_category") if row.get(name)]


@dataclass
class _Side:
    operations: List[Dict[str, Any]]
    frames: List[Dict[str, Any]]
    jank: List[Dict[str, Any]]
    events: List[Dict[str, Any]]
    trace_metadata: List[Dict[str, Any]]


class OperationPatternMiner:
    """S0-S3 implementation: contract, deterministic scan, trial patterns, output."""

    schema_version = "operation_context/0.1"

    def analyze(self, context: Mapping[str, Any]) -> Dict[str, Any]:
        _contract_log(logging.INFO, {"stage": "operation_contract_validation", "status": "started"})
        try:
            if not isinstance(context, Mapping):
                raise OperationContractError(
                    "operation_context must be an object", reason_code="CONTEXT_TYPE_INVALID",
                    remediation="传入包含 schema_version、analysis、target、baseline 的 mapping",
                )
            if context.get("schema_version") != self.schema_version:
                raise OperationContractError(
                    "unsupported schema_version: %s" % context.get("schema_version"),
                    reason_code="SCHEMA_VERSION_UNSUPPORTED", fields=("schema_version",),
                    remediation="schema_version 必须为 operation_context/0.1",
                )
            analysis = context.get("analysis") or {}
            if analysis.get("pipeline_type") != "android_app":
                raise OperationContractError(
                    "analysis.pipeline_type must be android_app",
                    reason_code="PIPELINE_TYPE_INVALID", table="analysis", fields=("pipeline_type",),
                    remediation="将 analysis.pipeline_type 设为 android_app；不要新增运行标识字段",
                )
            target = self._load_side(context.get("target"), "target")
            baseline = self._load_side(context.get("baseline"), "baseline")
            self._validate_relations(target, "target")
            self._validate_relations(baseline, "baseline")
            self._validate_pairing(target, baseline)
            self._normalize_ordering(target)
            self._normalize_ordering(baseline)
            _contract_log(logging.INFO, {
                "stage": "operation_contract_validation", "status": "completed",
                "target_rows": self._row_counts(target), "baseline_rows": self._row_counts(baseline),
            })
            target_summaries = self._summaries(target, "target")
            baseline_summaries = self._summaries(baseline, "baseline")
            pairs = self._pair(target_summaries, baseline_summaries)
            insights = self._insights(pairs)
            solutions = self._solutions(insights)
            visual_evidence = self._visual_evidence(pairs, insights)
        except OperationContractError as exc:
            _contract_log(logging.ERROR, exc.diagnostic())
            raise
        diagnostics: List[Dict[str, Any]] = [{"stage": "operation_pipeline_start", "status": "started"}]
        diagnostics.extend([
            {"stage": "full_scan_complete", "status": "completed", "operation_count": len(target_summaries) + len(baseline_summaries)},
            {"stage": "operation_pairing", "status": "completed", "pair_count": len(pairs)},
            {"stage": "pattern_candidate_summary", "status": "completed", "candidate_count": len(insights)},
            {"stage": "operation_pipeline_complete", "status": "completed"},
        ])
        return {
            "schema_version": "operation_mining_result/0.1",
            "manifest": {"frame_budget_ms": FRAME_BUDGET_MS, "model_calls": 0},
            "contract_diagnostics": diagnostics,
            "operation_pair_summaries": pairs,
            "canonical_insights": insights,
            "canonical_solutions": solutions,
            "visual_evidence": visual_evidence,
            "solution_portfolios": [],
            "oss_query_diagnostics": {"status": "not_requested", "planned_query_count": 0},
            "code_retrieval_diagnostics": {"status": "not_requested", "retrieval_count": 0},
        }

    def _load_side(self, raw: Any, name: str) -> _Side:
        if not isinstance(raw, Mapping):
            raise OperationContractError(
                "%s must be an object" % name, reason_code="SIDE_MISSING", table=name,
                remediation="target 与 baseline 都必须提供五张真实数据表",
            )
        side = _Side(*[_records(raw.get(field), "%s.%s" % (name, field)) for field in ("operations", "frames", "jank_frames", "events", "trace_metadata")])
        for field in ("operations", "frames", "trace_metadata"):
            if not getattr(side, field):
                raise OperationContractError(
                    "%s.%s must not be empty" % (name, field), reason_code="REQUIRED_TABLE_EMPTY",
                    table="%s.%s" % (name, field), invalid_count=0,
                    remediation="接入该侧真实%s查询结果；禁止用空表表示尚未适配" % field,
                )
        self._normalize_legacy_event_status(side.events, "%s.events" % name)
        for rows, fields, field_name in (
            (side.operations, OPERATION_REQUIRED, "operations"), (side.frames, FRAME_REQUIRED, "frames"),
            (side.jank, JANK_REQUIRED, "jank_frames"), (side.events, EVENT_REQUIRED, "events"),
            (side.trace_metadata, TRACE_REQUIRED, "trace_metadata"),
        ):
            _require(rows, fields, "%s.%s" % (name, field_name))
        operation_ids = {_key(row) for row in side.operations}
        if len(operation_ids) != len(side.operations):
            raise OperationContractError(
                "%s.operations has duplicate operation pairing keys" % name,
                reason_code="DUPLICATE_OPERATION_PAIR_KEY", table="%s.operations" % name,
                fields=OPERATION_KEYS, invalid_count=len(side.operations) - len(operation_ids),
                remediation="保证应用、用例、trial、操作序号组合唯一；不要用操作实例ID替代配对键",
            )
        self._validate_value_types(side, name)
        return side

    @staticmethod
    def _validate_value_types(side: _Side, name: str) -> None:
        numeric_tables = (
            (side.operations, "operations", ("thread_id", "atom_scene_operate_begin_time", "atom_scene_duration")),
            (side.frames, "frames", ("thread_id", "kernel_time", "function_cost", "running_time", "runnable_time",
                                              "sleep_time", "interrupt_sleep_time", "io_cost", "rt_running_time",
                                              "rt_runnable_time", "rt_sleep_time", "rt_interrupt_sleep_time")),
            (side.events, "events", ("timestamp", "end_timestamp")),
            (side.trace_metadata, "trace_metadata", ("trace_begin_time", "trace_duration")),
        )
        for rows, table, fields in numeric_tables:
            for field in fields:
                invalid: List[int] = []
                for index, row in enumerate(rows):
                    try:
                        value = float(row[field])
                    except (TypeError, ValueError):
                        invalid.append(index)
                        continue
                    if not math.isfinite(value) or value < 0:
                        invalid.append(index)
                if invalid:
                    raise OperationContractError(
                        "%s.%s.%s must be finite non-negative numeric values" % (name, table, field),
                        reason_code="NUMERIC_VALUE_INVALID", table="%s.%s" % (name, table), fields=(field,),
                        invalid_count=len(invalid), row_indexes=invalid,
                        remediation="在数据提供层按契约单位转换为非负数值；不要让 PerfSage 猜测单位或解析说明文字",
                    )
        for rows, table, begin, end in (
            (side.events, "events", "timestamp", "end_timestamp"),
        ):
            invalid = [index for index, row in enumerate(rows) if float(row[end]) < float(row[begin])]
            if invalid:
                raise OperationContractError(
                    "%s.%s end time precedes start time" % (name, table), reason_code="TIME_RANGE_INVALID",
                    table="%s.%s" % (name, table), fields=(begin, end),
                    invalid_count=len(invalid), row_indexes=invalid,
                    remediation="回查事件起止时间及微秒单位，禁止交换字段来绕过校验",
                )

    @staticmethod
    def _row_counts(side: _Side) -> Dict[str, int]:
        return {
            "operations": len(side.operations), "frames": len(side.frames),
            "jank_frames": len(side.jank), "events": len(side.events),
            "trace_metadata": len(side.trace_metadata),
        }

    @staticmethod
    def _validate_relations(side: _Side, name: str) -> None:
        operations = {_key(row): row for row in side.operations}
        frames_by_identity = {_frame_key(row): row for row in side.frames}
        trace_ids = {str(row["trace_path_id"]) for row in side.trace_metadata}
        for rows, table in ((side.frames, "frames"), (side.jank, "jank_frames"), (side.events, "events")):
            invalid = [index for index, row in enumerate(rows) if _key(row) not in operations]
            if invalid:
                raise OperationContractError(
                    "%s.%s contains rows without an operation" % (name, table),
                    reason_code="OPERATION_REFERENCE_NOT_FOUND", table="%s.%s" % (name, table),
                    fields=OPERATION_KEYS, invalid_count=len(invalid), row_indexes=invalid,
                    remediation="按四字段配对键回查操作归属；不能丢弃这些行或强行归入相邻操作",
                )
        invalid_jank = [index for index, row in enumerate(side.jank) if _frame_key(row) not in frames_by_identity]
        if invalid_jank:
            raise OperationContractError(
                "%s.jank_frames contains identities absent from full frames" % name,
                reason_code="JANK_FRAME_NOT_IN_FULL_FRAMES", table="%s.jank_frames" % name,
                fields=("trace_path_id", "function_name"), invalid_count=len(invalid_jank), row_indexes=invalid_jank,
                remediation="确保每条丢帧可用 trace_path_id + function_name 在同侧全量帧表精确命中",
            )
        invalid_thread = [index for index, row in enumerate(side.frames)
                          if str(row["thread_id"]) != str(operations[_key(row)]["thread_id"])]
        if invalid_thread:
            raise OperationContractError(
                "%s.frames thread_id differs from its operation" % name,
                reason_code="MAIN_THREAD_ID_MISMATCH", table="%s.frames" % name,
                fields=("thread_id",), invalid_count=len(invalid_thread), row_indexes=invalid_thread,
                remediation="operations.thread_id 与所属 frames.thread_id 都必须取应用主线程真实线程号",
            )
        invalid_trace = [index for index, row in enumerate(side.frames)
                         if str(row["trace_path_id"]) not in trace_ids]
        if invalid_trace:
            raise OperationContractError(
                "%s.frames references trace metadata that was not provided" % name,
                reason_code="TRACE_METADATA_NOT_FOUND", table="%s.frames" % name,
                fields=("trace_path_id",), invalid_count=len(invalid_trace), row_indexes=invalid_trace,
                remediation="为每个全量帧引用的 trace_path_id 提供同侧 trace_metadata，不要传本地路径代替标识",
            )

    @staticmethod
    def _validate_pairing(target: _Side, baseline: _Side) -> None:
        target_keys = {_key(row) for row in target.operations}
        baseline_keys = {_key(row) for row in baseline.operations}
        if target_keys != baseline_keys:
            raise OperationContractError(
                "target/baseline operation pairing keys differ",
                reason_code="TARGET_BASELINE_PAIR_KEYS_DIFFER", table="target.operations,baseline.operations",
                fields=OPERATION_KEYS, invalid_count=len(target_keys.symmetric_difference(baseline_keys)),
                remediation="目标与基线必须按应用、用例、trial、操作序号一一配对；无法配对的数据先由提供方处理",
            )
        baseline_by_key = {_key(row): row for row in baseline.operations}
        invalid = [index for index, row in enumerate(target.operations)
                   if row["atom_scene_operation"] != baseline_by_key[_key(row)]["atom_scene_operation"]]
        if invalid:
            raise OperationContractError(
                "paired operation semantic names differ", reason_code="PAIRED_OPERATION_NAME_MISMATCH",
                table="target.operations,baseline.operations", fields=("atom_scene_operation",),
                invalid_count=len(invalid), row_indexes=invalid,
                remediation="确认同一操作序号的语义名称一致；不要在 PerfSage 内模糊配对",
            )

    @staticmethod
    def _normalize_legacy_event_status(events: Sequence[Dict[str, Any]], name: str) -> None:
        """Keep operation_context/0.1 readable while making status canonical.

        Cross-scope input requires ``status``.  Existing internal operation
        payloads used ``type`` for click/swipe; converting only at this border
        avoids leaking the legacy name into new quality/lifecycle algorithms.
        """
        legacy = {
            "click": "input", "tap": "input", "swipe": "input", "input": "input",
            "start": "start", "resume": "resume", "pause": "pause", "stop": "stop",
        }
        for index, event in enumerate(events):
            status = event.get("status")
            if status is None and event.get("type") is not None:
                status = legacy.get(str(event["type"]).strip().lower())
                if status is not None:
                    event["status"] = status
            if status not in {"input", "start", "resume", "pause", "stop"}:
                raise OperationContractError(
                    "%s[%d].status must be input/start/resume/pause/stop; "
                    "legacy type can only be click/tap/swipe/input/start/resume/pause/stop" % (name, index),
                    reason_code="EVENT_STATUS_INVALID", table=name, fields=("status",),
                    row_indexes=(index,), remediation="status 只允许 input/start/resume/pause/stop；点击和滑动统一为 input",
                )

    @staticmethod
    def _normalize_ordering(side: _Side) -> None:
        """Sort raw records deterministically inside PerfSage.

        Ordering is an analysis implementation detail, not a source fact.  The
        provider may therefore return database-native row order.
        """
        side.operations.sort(key=_key)
        side.frames.sort(key=lambda row: (_key(row), float(row["kernel_time"])))
        side.jank.sort(key=lambda row: (_key(row), str(row["trace_path_id"]), str(row["function_name"])))
        side.events.sort(key=lambda row: (_key(row), float(row["timestamp"]), float(row["end_timestamp"])))
        side.trace_metadata.sort(key=lambda row: (str(row["test_version"]), str(row["test_date"]), str(row["trace_path_id"])))

    def _summaries(self, side: _Side, side_name: str) -> Dict[Tuple[Any, ...], Dict[str, Any]]:
        frames_by_op: Dict[Tuple[Any, ...], List[Dict[str, Any]]] = defaultdict(list)
        events_by_op = defaultdict(list)
        for event in side.events:
            events_by_op[_key(event)].append(event)
        for frame in side.frames:
            frames_by_op[_key(frame)].append(frame)
        jank_keys = {_frame_key(row) for row in side.jank}
        categories: Dict[Tuple[Any, ...], List[str]] = defaultdict(list)
        for row in side.jank:
            categories[_key(row)].extend(_root_categories(row))
        output: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
        for op in side.operations:
            key = _key(op)
            frames = frames_by_op.get(key, [])
            costs = [float(frame["function_cost"]) for frame in frames]
            jank_count = sum(_frame_key(frame) in jank_keys for frame in frames)
            overruns = [cost > FRAME_BUDGET_MS for cost in costs]
            runs = self._runs(overruns)
            states = {name: sum(float(frame[name]) for frame in frames) for name in (
                "running_time", "runnable_time", "sleep_time", "interrupt_sleep_time", "io_cost",
                "rt_running_time", "rt_runnable_time", "rt_sleep_time", "rt_interrupt_sleep_time",
            )}
            state_medians = {name: median(float(frame[name]) for frame in frames) if frames else 0.0
                             for name in ("running_time", "runnable_time", "sleep_time",
                                          "interrupt_sleep_time", "io_cost")}
            tid = str(op["thread_id"])
            output[key] = {
                "operation_id": _stable_id("op", (side_name,) + key), "side": side_name,
                "pair_key": list(key), "app_name": op["app_name"], "test_scene_name": op["test_scene_name"],
                "trial_id": op["test_scene_trial_id"], "operation_ordinal": op["operation_ordinal"],
                "operation_name": op["atom_scene_operation"], "thread_id": tid,
                "operation_duration_ms": float(op["atom_scene_duration"]) * 1000,
                "operation_start_us": float(op["atom_scene_operate_begin_time"]),
                "operation_type": _canonical_operation_type(op["operation_type"]), "semantic_ok": _semantic_ok(op),
                "frame_count": len(frames), "jank_count": jank_count,
                "pipeline_overrun_count": sum(overruns), "cumulative_overrun_ms": round(sum(max(0.0, cost - FRAME_BUDGET_MS) for cost in costs), 4),
                "consecutive_overrun_runs": [run for run in runs if run["length"] >= 2],
                "timeline": self._timeline(frames, jank_keys, float(op["atom_scene_operate_begin_time"])),
                "timeline_events": [{
                    "t_ms": (float(event["timestamp"]) - float(op["atom_scene_operate_begin_time"])) / 1000,
                    "end_ms": (float(event["end_timestamp"]) - float(op["atom_scene_operate_begin_time"])) / 1000,
                    "status": event.get("status", event.get("type", "")),
                    "thread_name": event["thread_name"],
                } for event in events_by_op[key][:200]],
                "timeline_event_count": len(events_by_op[key]),
                "function_cost": self._distribution(costs),
                # These are bounded, deterministic visual evidence.  They are
                # derived from every frame, rather than from the timeline's
                # display sample, so a chart never changes the conclusion.
                "distribution_evidence": self._distribution_evidence(costs),
                "state_sums_ms": states,
                "state_medians_ms": state_medians,
                "categories": sorted(set(categories[key])),
            }
        return output

    @staticmethod
    def _distribution(costs: Sequence[float]) -> Dict[str, Any]:
        payload = {"sample_count": len(costs), "median": median(costs) if costs else None, "max": max(costs) if costs else None}
        payload["p25"] = _nearest_rank(costs, 25)
        payload["p75"] = _nearest_rank(costs, 75)
        for percentile, minimum in ((90, 10), (95, 20), (99, 100)):
            payload["p%d" % percentile] = _nearest_rank(costs, percentile) if len(costs) >= minimum else None
        return payload

    @staticmethod
    def _distribution_evidence(costs: Sequence[float]) -> Dict[str, Any]:
        """Return an exact-statistics, bounded rendering representation.

        The ECDF payload is sampled only for drawing.  Counts, budget ratio and
        the box-plot statistics below are computed from the complete operation
        population.  This distinction matters when an operation has thousands
        of frames but an offline HTML report must remain compact.
        """
        values = sorted(float(cost) for cost in costs)
        if not values:
            return {"sample_count": 0, "boxplot": None, "ecdf": {"points": [], "under_budget_count": 0, "under_budget_ratio": None}}
        q1 = _nearest_rank(values, 25)
        med = _nearest_rank(values, 50)
        q3 = _nearest_rank(values, 75)
        iqr = q3 - q1
        low_fence, high_fence = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        inliers = [value for value in values if low_fence <= value <= high_fence]
        lower_whisker = min(inliers) if inliers else values[0]
        upper_whisker = max(inliers) if inliers else values[-1]
        # Keep at most ~100 stairs, and always retain points immediately around
        # the 60 Hz budget.  The count/ratio makes the threshold claim exact.
        stride = max(1, math.ceil(len(values) / 96))
        indexes = set(range(0, len(values), stride))
        indexes.add(len(values) - 1)
        for index in (bisect_left(values, FRAME_BUDGET_MS) - 1, bisect_left(values, FRAME_BUDGET_MS), bisect_right(values, FRAME_BUDGET_MS) - 1):
            if 0 <= index < len(values):
                indexes.add(index)
        under_budget = bisect_right(values, FRAME_BUDGET_MS)
        return {
            "sample_count": len(values),
            "boxplot": {
                "min": values[0], "q1": q1, "median": med, "q3": q3, "max": values[-1],
                "lower_whisker": lower_whisker, "upper_whisker": upper_whisker,
                "outlier_count": len(values) - len(inliers),
            },
            "ecdf": {
                "points": [{"cost_ms": values[index], "ratio": round((index + 1) / len(values), 6)} for index in sorted(indexes)],
                "under_budget_count": under_budget,
                "under_budget_ratio": round(under_budget / len(values), 6),
            },
        }

    @staticmethod
    def _runs(values: Sequence[bool]) -> List[Dict[str, int]]:
        output: List[Dict[str, int]] = []
        start = None
        for index, value in enumerate(list(values) + [False]):
            if value and start is None:
                start = index
            if not value and start is not None:
                output.append({"start_index": start, "end_index": index - 1, "length": index - start})
                start = None
        return output

    @staticmethod
    def _timeline(frames: Sequence[Mapping[str, Any]], jank_keys: set, operation_start: Optional[float] = None) -> Dict[str, Any]:
        """Bounded render payload; preserve every formal jank point during sampling."""
        total = len(frames)
        if total <= 240:
            selected = list(enumerate(frames))
        else:
            stride = max(1, math.ceil(total / 220))
            selected_indexes = set(range(0, total, stride))
            selected_indexes.update(index for index, frame in enumerate(frames) if _frame_key(frame) in jank_keys)
            selected_indexes.add(total - 1)
            selected = [(index, frames[index]) for index in sorted(selected_indexes)]
        start = operation_start if operation_start is not None else float(frames[0]["kernel_time"]) if frames else 0.0
        return {"total_frame_count": total, "sampled": len(selected) != total, "points": [{
            "index": index, "t_ms": round((float(frame["kernel_time"]) - start) / 1000.0, 4),
            "frame_key": "::".join(_frame_key(frame)),
            "is_display": frame.get("is_display"),
            "cost_ms": float(frame["function_cost"]), "is_jank": _frame_key(frame) in jank_keys,
            "is_pipeline_overrun": float(frame["function_cost"]) > FRAME_BUDGET_MS,
        } for index, frame in selected]}

    def _pair(self, target: Mapping[Tuple[Any, ...], Dict[str, Any]], baseline: Mapping[Tuple[Any, ...], Dict[str, Any]]) -> List[Dict[str, Any]]:
        if set(target) != set(baseline):
            raise OperationContractError("target/baseline operation pairing keys differ")
        pairs: List[Dict[str, Any]] = []
        for key in sorted(target):
            item, base = target[key], baseline[key]
            if item["operation_name"] != base["operation_name"]:
                raise OperationContractError("paired operation semantic names differ")
            delta = item["function_cost"]["median"] - base["function_cost"]["median"] if item["function_cost"]["median"] is not None and base["function_cost"]["median"] is not None else None
            direction = "not_comparable" if delta is None else "regressed" if delta > 0.5 else "improved" if delta < -0.5 else "unchanged"
            pairs.append({"pair_id": _stable_id("pair", key), "pair_key": list(key), "target": item, "baseline": base,
                          "median_paired_delta_ms": delta, "direction": direction,
                          "jank_delta": item["jank_count"] - base["jank_count"],
                          "pipeline_overrun_delta": item["pipeline_overrun_count"] - base["pipeline_overrun_count"]})
        return pairs

    def _insights(self, pairs: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        grouped: Dict[Tuple[str, str, Any], List[Mapping[str, Any]]] = defaultdict(list)
        for pair in pairs:
            target = pair["target"]
            grouped[(target["app_name"], target["test_scene_name"], target["operation_ordinal"])].append(pair)
        output: List[Dict[str, Any]] = []
        for group_key, group in grouped.items():
            regressions = [item for item in group if item["direction"] == "regressed"]
            improvements = [item for item in group if item["direction"] == "improved"]
            if not regressions:
                continue
            classification = "repeated_regression" if len(regressions) >= 2 and not improvements else "mixed_regression_observation" if improvements else "single_trial_observation"
            frames = sum(item["target"]["jank_count"] for item in regressions)
            patterns = sorted({category for item in regressions for category in item["target"]["categories"]})
            fingerprint = (classification, group_key, tuple(patterns))
            output.append({
                "canonical_insight_id": _stable_id("insight", fingerprint), "analysis_scope": "atom_operation",
                "display_scope": "atom_operation", "pattern_type": classification,
                "affected_trial_count": len(regressions), "comparable_trial_count": len(group),
                "affected_jank_frames": frames, "perfsage_categories": patterns,
                "representative_pair_ids": [item["pair_id"] for item in regressions[:3]],
                "evidence_status": "rule_confirmed", "action_status": "needs_trace_fact",
            })
        return sorted(output, key=lambda item: (-item["affected_jank_frames"], -item["affected_trial_count"], item["canonical_insight_id"]))

    @staticmethod
    def _visual_evidence(pairs: Sequence[Mapping[str, Any]], insights: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """Build scope-specific visual facts without treating frames as independent trials."""
        comparable_trials: Dict[Tuple[str, str], set] = defaultdict(set)
        improved_scopes = set()
        priority_groups: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for pair in pairs:
            target = pair["target"]
            scope = (target.get("app_name", "未知应用"), target.get("test_scene_name", "未知用例"))
            comparable_trials[scope].add(target.get("trial_id"))
            if pair.get("direction") == "improved":
                improved_scopes.add(scope)
            if pair.get("direction") != "regressed":
                continue
            item = priority_groups.setdefault(scope, {
                "app_name": scope[0], "test_scene_name": scope[1],
                "label": " / ".join(scope), "effect_values": [], "affected_trials": set(),
                "affected_jank_frames": 0, "target_jank_frames": 0, "baseline_jank_frames": 0,
            })
            if pair.get("median_paired_delta_ms") is not None:
                item["effect_values"].append(float(pair["median_paired_delta_ms"]))
            item["affected_trials"].add(target.get("trial_id"))
            item["target_jank_frames"] += target["jank_count"]
            item["baseline_jank_frames"] += pair["baseline"]["jank_count"]
            item["affected_jank_frames"] += target["jank_count"]

        insight_ids_by_scope: Dict[Tuple[str, str], List[str]] = defaultdict(list)
        pair_by_id = {pair["pair_id"]: pair for pair in pairs}
        for insight in insights:
            linked = [pair_by_id[pair_id] for pair_id in insight.get("representative_pair_ids", []) if pair_id in pair_by_id]
            if linked:
                target = linked[0]["target"]
                insight_ids_by_scope[(target["app_name"], target["test_scene_name"])].append(insight["canonical_insight_id"])

        priority = []
        for scope, item in priority_groups.items():
            affected_trial_count = len(item.pop("affected_trials"))
            effects = item.pop("effect_values")
            comparable_trial_count = len(comparable_trials[scope])
            item.update({
                "insight_ids": sorted(insight_ids_by_scope.get(scope, [])),
                "effect_ms": round(median(effects), 4) if effects else None,
                "jank_delta": item["target_jank_frames"] - item["baseline_jank_frames"],
                "repeated_trial_count": affected_trial_count,
                "comparable_trial_count": comparable_trial_count,
                "pattern_type": "mixed_regression_observation" if scope in improved_scopes else "repeated_regression" if affected_trial_count >= 2 else "single_trial_observation",
            })
            priority.append(item)

        matrix: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for pair in pairs:
            app = pair["target"]["app_name"]
            categories = set(pair["target"].get("categories", [])) | set(pair["baseline"].get("categories", []))
            for category in categories:
                cell = matrix.setdefault((category, app), {"category": category, "app_name": app, "target_jank_count": 0, "baseline_jank_count": 0})
                if category in pair["target"].get("categories", []):
                    cell["target_jank_count"] += pair["target"]["jank_count"]
                if category in pair["baseline"].get("categories", []):
                    cell["baseline_jank_count"] += pair["baseline"]["jank_count"]
        category_app_delta = []
        for item in matrix.values():
            item["delta_jank_count"] = item["target_jank_count"] - item["baseline_jank_count"]
            category_app_delta.append(item)

        by_app_scene: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
        by_scene: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
        for pair in pairs:
            target, baseline = pair["target"], pair["baseline"]
            point = {
                "pair_id": pair["pair_id"], "trial_id": target["trial_id"], "operation_ordinal": target["operation_ordinal"],
                "operation_name": target["operation_name"], "direction": pair["direction"],
                "median_delta_ms": pair["median_paired_delta_ms"],
                "target_median_ms": target["function_cost"]["median"], "baseline_median_ms": baseline["function_cost"]["median"],
                "target_jank_rate": round(target["jank_count"] / max(1, target["frame_count"]), 6),
                "baseline_jank_rate": round(baseline["jank_count"] / max(1, baseline["frame_count"]), 6),
            }
            scope = (target["app_name"], target["test_scene_name"])
            by_app_scene[scope].append(point)
            by_scene[scope].append(point)
        scoped_pairs = [{"app_name": key[0], "test_scene_name": key[1], "points": sorted(rows, key=lambda item: (str(item["trial_id"]), item["operation_ordinal"]))} for key, rows in by_app_scene.items()]
        return {
            "version_priority_frontier": sorted(priority, key=lambda item: (-item["affected_jank_frames"], -(item["effect_ms"] or 0))),
            "category_app_delta_matrix": sorted(category_app_delta, key=lambda item: (item["category"], item["app_name"])),
            "application_scene_pairs": sorted(scoped_pairs, key=lambda item: (item["app_name"], item["test_scene_name"])),
            # The same source is intentionally exposed by scene so the report
            # can show trial x operation matrices without re-aggregating frames.
            "scene_operation_pairs": sorted(scoped_pairs, key=lambda item: (item["app_name"], item["test_scene_name"])),
        }

    def _solutions(self, insights: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        """Create bounded, reviewable next actions; do not invent missing Trace facts."""
        playbooks = {
            "io_blocking": ("定位并移出绘制关键窗口中的IO", ["io_file", "io_call_context"], "将已确认的同步读取改为缓存、预取或关键窗口外执行；文件语义与一致性约束确认前不建议删除或永久缓存。"),
            "sleep_blocking": ("定位主线程等待依赖并缩短关键同步边界", ["blocking_threads", "wait_context"], "基于实际阻塞者确定锁、Binder或业务等待边界后，缩短临界区并移出IO/计算；不直接调整优先级。"),
            "lock_contention": ("缩短已确认锁竞争的持锁路径", ["lock_object", "blocking_thread_caller"], "确认锁对象与持锁方后，把IO和重计算移出临界区，必要时拆分锁粒度；缺少锁对象时不指定锁实现。"),
            "priority_inversion": ("检查依赖链后治理优先级反转", ["blocking_threads", "priority", "scheduler_state"], "先缩短阻塞链关键路径并检查间接依赖；只有链路完整时才评估优先级或调度组调整，避免反转传递。"),
            "shader_compilation": ("治理绘制关键窗口中的Shader编译", ["shader_event", "gpu_model", "artifact_lifecycle"], "确认编译产物和机型适用范围后，优先复用产物或有限预热；不执行无条件全量预热。"),
            "jit_compilation": ("治理关键交互中的JIT编译", ["jit_event", "compilation_context"], "确认JIT发生点后，评估Baseline Profile、热点稳定化或代码缓存策略；不以单次耗时直接断言缓存失效。"),
            "gpu_long_task": ("定位RenderThread/GPU关键区间", ["gpu_event", "render_function"], "先区分Shader、Buffer和GPU任务事实，再确定绘制合并、资源复用或产物治理动作。"),
        }
        results: List[Dict[str, Any]] = []
        for insight in insights:
            for category in insight.get("perfsage_categories", []):
                if category not in playbooks:
                    continue
                title, facts, action = playbooks[category]
                solution_id = _stable_id("solution", (insight["canonical_insight_id"], category))
                results.append({
                    "canonical_solution_id": solution_id,
                    "canonical_insight_id": insight["canonical_insight_id"],
                    "solution_fingerprint": _stable_id("fingerprint", (category, title)),
                    "perfsage_category": category,
                    "title": title,
                    "analysis_scope": insight["analysis_scope"],
                    "affected_jank_frames": insight["affected_jank_frames"],
                    "action_status": "needs_trace_fact",
                    "missing_decision_facts": facts,
                    "actions": [{"action_type": "conditional_implementation", "implementation_boundary": action}],
                    "modeled_saving_upper_bound_ms": None,
                    "model_refinement": "not_selected_by_budget",
                })
        return sorted(results, key=lambda item: (-item["affected_jank_frames"], item["canonical_solution_id"]))
