from __future__ import annotations

import math
import re
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence


DEFAULT_JANK_THRESHOLD_MS = 16.67
ROOT_CAUSE_SLOTS = 3

_IMPACT_SUFFIX = re.compile(
    r"[（(]\s*影响时(?:长|差)\s*[:：]?\s*([0-9]+(?:\.[0-9]+)?)\s*ms\s*[）)]\s*$",
    re.IGNORECASE,
)

_COLUMN_ALIASES = {
    "matched_function_name": ("matched_fucntion_name",),
    "function_cost": ("fucntion_cost",),
    "matched_function_cost": ("matched_fucntion_cost",),
}


class FrameDataError(ValueError):
    """Raised when the frame table cannot satisfy the PerfSage contract."""


@dataclass(frozen=True)
class EffectiveCause:
    rank: int
    root_cause_id: str
    name: str
    category: str
    evidence: str
    impact_ms: Optional[float]
    source: str
    actionable: bool
    context: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class FrameRecord:
    frame_key: str
    trace_path_id: str
    function_name: str
    matched_trace_path_id: str
    matched_function_name: str
    app_name: str
    test_scene_name: str
    atom_scene_operation: str
    function_cost_ms: float
    matched_function_cost_ms: Optional[float]
    matched_status: str
    match_reason: str = ""
    causes: List[EffectiveCause] = field(default_factory=list)
    trace_url: str = ""
    base_trace_url: str = ""


@dataclass(frozen=True)
class CauseAggregate:
    frame_key: str
    root_cause_id: str
    cause_rank: int
    cause_name: str
    category: str
    sources: List[str]
    scope_level: str
    scope_key: str
    affected_frames: int
    affected_apps: int
    affected_tests: int
    affected_atoms: int
    total_attributed_ms: Optional[float]
    max_frame_impact_ms: Optional[float]
    sample_frame_keys: List[str]
    sample_evidence: List[str]
    context_summary: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FrameAnalysisInput:
    jank_threshold_ms: float
    frame_count: int
    matched_frame_count: int
    unmatched_frame_count: int
    frames: List[FrameRecord]
    cause_aggregates: List[CauseAggregate]
    warnings: List[str]

    def to_dict(self, include_frames: bool = False) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "jank_threshold_ms": self.jank_threshold_ms,
            "frame_count": self.frame_count,
            "matched_frame_count": self.matched_frame_count,
            "unmatched_frame_count": self.unmatched_frame_count,
            "cause_aggregates": [item.to_dict() for item in self.cause_aggregates],
            "warnings": list(self.warnings),
        }
        if include_frames:
            result["frames"] = [asdict(item) for item in self.frames]
        return result


class FrameDataAdapter:
    """Normalize the internal frame DataFrame without depending on pandas."""

    def __init__(self, jank_threshold_ms: float = DEFAULT_JANK_THRESHOLD_MS):
        if not math.isfinite(jank_threshold_ms) or jank_threshold_ms <= 0:
            raise FrameDataError("jank_threshold_ms must be finite and positive")
        self.jank_threshold_ms = float(jank_threshold_ms)

    def build(self, frame_data: Any) -> FrameAnalysisInput:
        rows = _records(frame_data)
        frames = [self._normalize_row(row, index) for index, row in enumerate(rows)]
        _validate_batch_identity(frames)
        warnings: List[str] = []
        if any(
            cause.source == "unknown" for frame in frames for cause in frame.causes
        ):
            warnings.append(
                "部分根因缺少cause_source，已按unknown接入；生产数据应提供rule_confirmed、"
                "codrax_validated或oss_fallback"
            )
        if any(
            cause.actionable and cause.impact_ms is None
            for frame in frames
            for cause in frame.causes
        ):
            warnings.append("部分正式根因缺少impact_ms，不能参与收益时长估算")
        aggregates = aggregate_causes(frames)
        return FrameAnalysisInput(
            jank_threshold_ms=self.jank_threshold_ms,
            frame_count=len(frames),
            matched_frame_count=sum(
                1 for frame in frames if frame.matched_status != "未匹配"
            ),
            unmatched_frame_count=sum(
                1 for frame in frames if frame.matched_status == "未匹配"
            ),
            frames=frames,
            cause_aggregates=aggregates,
            warnings=warnings,
        )

    def _normalize_row(self, raw: Mapping[str, Any], index: int) -> FrameRecord:
        row = _with_aliases(raw, row_index=index)
        trace_id = _text(row.get("trace_path_id"))
        function_name = _text(row.get("function_name"))
        if not trace_id or not function_name:
            raise FrameDataError(
                "row %d requires trace_path_id and function_name" % index
            )
        function_cost = _required_float(row.get("function_cost"), "function_cost", index)
        causes = [
            cause
            for rank in range(1, ROOT_CAUSE_SLOTS + 1)
            for cause in [self._cause(row, rank)]
            if cause is not None
        ]
        return FrameRecord(
            frame_key=trace_id + "::" + function_name,
            trace_path_id=trace_id,
            function_name=function_name,
            matched_trace_path_id=_text(row.get("matched_trace_path_id")),
            matched_function_name=_text(row.get("matched_function_name")),
            app_name=_text(row.get("app_name")) or "未知应用",
            test_scene_name=_text(row.get("test_scene_name")) or "未知测试用例",
            atom_scene_operation=_text(row.get("atom_scene_operation")) or "未知原子操作",
            function_cost_ms=function_cost,
            matched_function_cost_ms=_optional_float(row.get("matched_function_cost")),
            matched_status=_text(row.get("matched_status")) or "未匹配",
            match_reason=_text(row.get("match_reason")),
            causes=causes,
            trace_url=_text(row.get("trace_url")),
            base_trace_url=_text(row.get("base_trace_url")),
        )

    def _cause(self, row: Mapping[str, Any], rank: int) -> Optional[EffectiveCause]:
        name = _text(row.get("codrax_cause_%d" % rank))
        source = _text(row.get("cause_source_%d" % rank))
        if not name and source == "oss_fallback":
            name = _text(row.get("oss_cause_%d" % rank))
        if not name:
            return None
        evidence = _text(row.get("evidence_%d" % rank))
        impact = _optional_float(row.get("codrax_impact_ms_%d" % rank))
        if impact is None:
            impact = parse_impact_ms(evidence)
        source = source or "unknown"
        root_cause_id = _text(row.get("root_cause_id_%d" % rank))
        if not root_cause_id and rank == 1:
            root_cause_id = _text(row.get("root_cause_id"))
        if not root_cause_id and source != "oss_fallback":
            raise FrameDataError("root_cause_id_%d is required for cause %s" % (rank, name))
        category = _text(row.get("perfsage_category_%d" % rank))
        if not category and rank == 1:
            category = _text(row.get("perfsage_category"))
        if not category and source == "oss_fallback":
            category = "unmapped"
        if not category:
            raise FrameDataError(
                "perfsage_category_%d is required for root_cause_id=%s"
                % (rank, root_cause_id)
            )
        return EffectiveCause(
            rank=rank,
            root_cause_id=root_cause_id,
            name=name,
            category=category,
            evidence=evidence,
            impact_ms=impact,
            source=source,
            actionable=source != "oss_fallback",
            context=_cause_context(row, rank),
        )


def aggregate_causes(frames: Sequence[FrameRecord]) -> List[CauseAggregate]:
    result = []
    for frame in frames:
        groups: Dict[str, List[EffectiveCause]] = {}
        for cause in frame.causes:
            if not cause.actionable:
                continue
            groups.setdefault(cause.root_cause_id, []).append(cause)
        for root_cause_id, member_causes in groups.items():
            primary = min(member_causes, key=lambda item: item.rank)
            impacts = [
                cause.impact_ms
                for cause in member_causes
                if cause.impact_ms is not None
            ]
            evidence = _unique(
                cause.evidence for cause in member_causes if cause.evidence
            )[:3]
            result.append(
                CauseAggregate(
                    frame_key=frame.frame_key,
                    root_cause_id=root_cause_id,
                    cause_rank=primary.rank,
                    cause_name=primary.name,
                    category=primary.category,
                    sources=sorted({cause.source for cause in member_causes}),
                    scope_level="frame",
                    scope_key=frame.frame_key,
                    affected_frames=1,
                    affected_apps=1,
                    affected_tests=1,
                    affected_atoms=1,
                    total_attributed_ms=sum(impacts) if impacts else None,
                    max_frame_impact_ms=max(impacts) if impacts else None,
                    sample_frame_keys=[frame.frame_key],
                    sample_evidence=evidence,
                    context_summary=_aggregate_context([frame], member_causes),
                )
            )
    return result


def parse_impact_ms(evidence: str) -> Optional[float]:
    match = _IMPACT_SUFFIX.search(evidence or "")
    return float(match.group(1)) if match else None


def _validate_batch_identity(frames: Sequence[FrameRecord]) -> None:
    frame_keys = [frame.frame_key for frame in frames]
    if len(frame_keys) != len(set(frame_keys)):
        raise FrameDataError("frame_key must be unique within one input batch")
    category_by_id: Dict[str, str] = {}
    for frame in frames:
        for cause in frame.causes:
            if not cause.root_cause_id:
                continue
            previous = category_by_id.setdefault(cause.root_cause_id, cause.category)
            if previous != cause.category:
                raise FrameDataError(
                    "root_cause_id=%s maps to multiple perfsage_category values: %s, %s"
                    % (cause.root_cause_id, previous, cause.category)
                )


def _records(frame_data: Any) -> List[Mapping[str, Any]]:
    if hasattr(frame_data, "to_dict"):
        try:
            rows = frame_data.to_dict(orient="records")
        except TypeError:
            rows = None
        if isinstance(rows, list):
            return rows
    if isinstance(frame_data, Iterable) and not isinstance(frame_data, (str, bytes, Mapping)):
        rows = list(frame_data)
        if all(isinstance(row, Mapping) for row in rows):
            return rows
    raise FrameDataError("frame_data must be a pandas DataFrame or iterable of mappings")


def _with_aliases(raw: Mapping[str, Any], *, row_index: Optional[int] = None) -> Dict[str, Any]:
    context = _perfsage_context_mapping(raw, row_index=row_index)
    row = dict(raw)
    # perfsage_context is the sole PerfSage fact source. Flat columns remain only
    # for legacy report rendering and must never override the structured contract.
    if context:
        from .contract_validation import ContractValidationError, validate_perfsage_context
        try:
            validate_perfsage_context(context, context_index=row_index)
        except ContractValidationError as exc:
            raise FrameDataError(
                "perfsage_context %s invalid: %s"
                % (_text(context.get("schema_version")) or "missing", exc)
            ) from exc
        row.update(_expand_perfsage_context(context))
    for canonical, aliases in _COLUMN_ALIASES.items():
        if canonical in row:
            continue
        for alias in aliases:
            if alias in row:
                row[canonical] = row[alias]
                break
    return row


def _perfsage_context_mapping(
    raw: Mapping[str, Any], *, row_index: Optional[int]
) -> Dict[str, Any]:
    """Parse a contract cell strictly while keeping legacy rows compatible."""
    if "perfsage_context" not in raw:
        return {}
    value = raw.get("perfsage_context")
    if isinstance(value, Mapping):
        if value:
            return dict(value)
        from .contract_validation import log_contract_cell_failure
        log_contract_cell_failure(
            context_index=row_index,
            rule_code="SHAPE_MISMATCH",
            actual_type="empty object",
        )
        raise FrameDataError(
            "row %d perfsage_context must not be an empty object" % (row_index or 0)
        )
    text = _text(value)
    if not text:
        # A truly absent/empty cell remains compatible with legacy flat rows.
        return {}
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError, json.JSONDecodeError):
        from .contract_validation import log_contract_cell_failure
        log_contract_cell_failure(
            context_index=row_index,
            rule_code="INVALID_JSON",
            actual_type="string",
        )
        raise FrameDataError(
            "row %d perfsage_context is not valid JSON" % (row_index or 0)
        ) from None
    if not isinstance(parsed, Mapping):
        from .contract_validation import log_contract_cell_failure
        log_contract_cell_failure(
            context_index=row_index,
            rule_code="TYPE_MISMATCH",
            actual_type=(
                "array" if isinstance(parsed, list) else type(parsed).__name__
            ),
        )
        raise FrameDataError(
            "row %d perfsage_context must decode to an object" % (row_index or 0)
        )
    return dict(parsed)


def _expand_perfsage_context(context: Mapping[str, Any]) -> Dict[str, Any]:
    version = _text(context.get("schema_version"))
    if version and version not in {"1.0", "2.0", "2.1"}:
        raise FrameDataError("unsupported perfsage_context.schema_version=%s" % version)
    frame_key = context.get("frame_key") or {}
    scene = context.get("scene") or {}
    metrics = context.get("frame_metrics") or {}
    comparison = context.get("comparison") or {}
    diagnostic = context.get("diagnostic_context") or {}
    device = diagnostic.get("device") or {}
    baseline_frame_key = comparison.get("baseline_frame_key") or {}
    row: Dict[str, Any] = {
        "trace_path_id": frame_key.get("trace_path_id"),
        "function_name": frame_key.get("function_name"),
        "app_name": scene.get("app_name"),
        "test_scene_name": scene.get("test_scene_name"),
        "atom_scene_operation": scene.get("atom_scene_operation"),
        "function_cost": metrics.get("function_cost_ms"),
        "matched_function_name": baseline_frame_key.get("function_name") or metrics.get("matched_function_name"),
        "matched_function_cost": comparison.get("baseline_cost_ms", metrics.get("matched_function_cost_ms")),
        "running": metrics.get("running_ms"),
        "runnable": metrics.get("runnable_ms"),
        "sleep": metrics.get("sleep_ms"),
        "d": metrics.get("d_ms"),
        "io": metrics.get("io_ms"),
        "matched_status": comparison.get("matched_status"),
        "matched_trace_path_id": baseline_frame_key.get("trace_path_id") or comparison.get("matched_trace_path_id"),
        "match_reason": comparison.get("match_reason"),
        "trace_url": context.get("trace_url"),
        "base_trace_url": context.get("base_trace_url"),
        "device_model": device.get("model"),
        "gpu_model": device.get("gpu_model"),
    }
    shared_cause_context = {
        key: value
        for key, value in diagnostic.items()
        if key != "device" and value not in (None, "", [], {})
    }
    blocked_functions = diagnostic.get("main_thread_blocked_functions")
    if isinstance(blocked_functions, list) and blocked_functions:
        shared_cause_context.setdefault("main_blocked_function", blocked_functions[0])
        shared_cause_context.setdefault("main_blocked_functions", blocked_functions)
    causes = [item for item in (context.get("root_causes") or []) if isinstance(item, Mapping)]
    causes.sort(key=lambda item: _optional_float(item.get("rank")) or ROOT_CAUSE_SLOTS + 1)
    for rank, cause in enumerate(causes[:ROOT_CAUSE_SLOTS], 1):
        source = _text(cause.get("source"))
        source = {
            "codrax": "codrax_validated",
            "rule": "rule_confirmed",
            "oss": "oss_fallback",
        }.get(source, source)
        cause_context = dict(shared_cause_context)
        if isinstance(cause.get("context"), Mapping):
            cause_context.update(cause["context"])
        row.update(
            {
                "root_cause_id_%d" % rank: cause.get("root_cause_id"),
                "perfsage_category_%d" % rank: cause.get("perfsage_category"),
                "codrax_cause_%d" % rank: cause.get("cause"),
                "oss_cause_%d" % rank: cause.get("cause") if source == "oss_fallback" else None,
                "evidence_%d" % rank: cause.get("evidence"),
                "codrax_impact_ms_%d" % rank: cause.get("impact_ms"),
                "cause_source_%d" % rank: source,
                "cause_context_json_%d" % rank: cause_context,
            }
        )
    fallback = context.get("fallback_root_cause")
    if not causes and isinstance(fallback, Mapping) and fallback.get("cause"):
        fallback_context = dict(shared_cause_context)
        if isinstance(fallback.get("context"), Mapping):
            fallback_context.update(fallback["context"])
        row.update(
            {
                "root_cause_id_1": "",
                "perfsage_category_1": fallback.get("perfsage_category") or "unmapped",
                "codrax_cause_1": fallback.get("cause"),
                "oss_cause_1": fallback.get("cause"),
                "evidence_1": fallback.get("evidence"),
                "codrax_impact_ms_1": None,
                "cause_source_1": "oss_fallback",
                "cause_context_json_1": fallback_context,
            }
        )
    return row


def _text(value: Any) -> str:
    if value is None:
        return ""
    try:
        if value != value:
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def _optional_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _required_float(value: Any, field_name: str, row_index: int) -> float:
    number = _optional_float(value)
    if number is None or number < 0:
        raise FrameDataError("row %d requires non-negative numeric %s" % (row_index, field_name))
    return number


def _cause_context(row: Mapping[str, Any], rank: int) -> Dict[str, Any]:
    raw = _json_mapping(row.get("cause_context_json_%d" % rank))
    context = dict(raw)
    if "main_blocked_function" not in context and "main_thread_blocked_function" in context:
        context["main_blocked_function"] = context["main_thread_blocked_function"]
    # Legacy inputs normalize once; never maintain two statistic collections.
    for alias in ("wakeup_blocking_threads", "wakeup_chain"):
        legacy = context.pop(alias, None)
        if legacy is not None and "blocking_threads" not in context:
            context["blocking_threads"] = legacy
    direct_fields = {
        "thread_name": "cause_thread_name_%d" % rank,
        "thread_role": "cause_thread_role_%d" % rank,
        "process_name": "cause_process_name_%d" % rank,
        "resource_name": "cause_resource_name_%d" % rank,
        "phase_name": "cause_phase_name_%d" % rank,
        "main_blocked_function": "main_blocked_function_%d" % rank,
        "gc_name": "gc_name_%d" % rank,
        "target_supply": "target_supply_%d" % rank,
        "baseline_supply": "baseline_supply_%d" % rank,
        "caller": "binder_caller_%d" % rank,
        "server": "binder_server_%d" % rank,
        "transaction": "binder_transaction_%d" % rank,
        "wait_ms": "binder_wait_ms_%d" % rank,
    }
    for target, source in direct_fields.items():
        value = row.get(source)
        if target not in context and _text(value):
            context[target] = value
    list_fields = {
        "io_files": "io_files_json_%d" % rank,
        "blocking_threads": "blocking_threads_json_%d" % rank,
        "high_load_threads": "high_load_threads_json_%d" % rank,
        # 该字段是经上游聚合后的阻塞线程统计，不再包含谁唤醒谁的有向关系。
    }
    for target, source in list_fields.items():
        if target not in context:
            value = _json_list(row.get(source))
            if value:
                context[target] = value
    if "blocking_threads" not in context:
        key_threads = _json_list(row.get("key_thread_info_json_%d" % rank))
        if key_threads:
            context["blocking_threads"] = key_threads
    high_load_threads = context.get("high_load_threads")
    if isinstance(high_load_threads, list):
        normalized_threads = []
        for item in high_load_threads:
            if not isinstance(item, Mapping):
                continue
            normalized = dict(item)
            if "cpu_load" not in normalized and "cpu_load_ms" in normalized:
                normalized["cpu_load"] = normalized.pop("cpu_load_ms")
            normalized_threads.append(normalized)
        context["high_load_threads"] = normalized_threads
    for field in ("blocking_threads",):
        values = context.get(field)
        if not isinstance(values, list):
            continue
        normalized_values = []
        for item in values:
            if not isinstance(item, Mapping):
                continue
            normalized = dict(item)
            aliases = {
                "blocked_main_ms": "cost",
                "running_ms": "running_time",
                "runnable_ms": "runnable_time",
                "sleep_ms": "sleep_time",
                "d_ms": "d_time",
                "io_ms": "io_time",
                "cpu_supply": "mean_supply",
                "io_files": "io_file",
            }
            for old, new in aliases.items():
                if new not in normalized and old in normalized:
                    normalized[new] = normalized.pop(old)
            # executing_function was previously guessed by PerfSage. It is not
            # available in the internal blocking-thread statistics contract.
            normalized.pop("executing_function", None)
            normalized_values.append(normalized)
        context[field] = normalized_values
    if "io_file" not in context and "io_files" in context:
        context["io_file"] = context.pop("io_files")
    context.setdefault("main_blocked_function", _text(row.get("function_name")))
    context.setdefault("scenario", _scenario(row))
    if _text(row.get("device_model")):
        context.setdefault("device_model", _text(row.get("device_model")))
    if _text(row.get("gpu_model")):
        context.setdefault("gpu_model", _text(row.get("gpu_model")))
    return {key: value for key, value in context.items() if value not in (None, "", [], {})}


def _aggregate_context(
    frames: Sequence[FrameRecord], causes: Sequence[EffectiveCause]
) -> Dict[str, Any]:
    contexts = [cause.context for cause in causes]
    summary: Dict[str, Any] = {
        "scenarios": _unique_context_values(contexts, "scenario", 5),
        "main_blocked_functions": _unique_context_values(
            contexts, "main_blocked_function", 5
        ),
        "thread_names": _unique_context_values(contexts, "thread_name", 5),
        "thread_roles": _unique_context_values(contexts, "thread_role", 5),
        "process_names": _unique_context_values(contexts, "process_name", 5),
        "resource_names": _unique_context_values(contexts, "resource_name", 5),
        "phase_names": _unique_context_values(contexts, "phase_name", 5),
        "gc_names": _unique_context_values(contexts, "gc_name", 5),
        "device_models": _unique_context_values(contexts, "device_model", 5),
        "gpu_models": _unique_context_values(contexts, "gpu_model", 5),
    }
    explicit_blocked = []
    for context in contexts:
        for value in context.get("main_blocked_functions", []) or []:
            if value not in explicit_blocked:
                explicit_blocked.append(value)
    if explicit_blocked:
        summary["main_blocked_functions"] = _unique(
            list(summary.get("main_blocked_functions", [])) + explicit_blocked
        )[:5]
    call_stack_functions = []
    frame_func_info = []
    for context in contexts:
        # trace_points is a temporary compatibility alias. Internal production
        # data only needs to provide call_stack_functions.
        for field in ("call_stack_functions", "trace_points"):
            for value in context.get(field, []) or []:
                if value not in call_stack_functions:
                    call_stack_functions.append(value)
        for item in context.get("frame_func_info", []) or []:
            marker = json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)
            if marker not in {
                json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
                for value in frame_func_info
            }:
                frame_func_info.append(item)
    if call_stack_functions:
        summary["call_stack_functions"] = call_stack_functions[:10]
    if frame_func_info:
        summary["frame_func_info"] = frame_func_info[:20]
        summary["frame_function_names"] = _function_names_from_info(frame_func_info)[:10]
    io_files = _merge_counted_items(contexts, "io_file", "path", "count")
    if io_files:
        summary["io_files"] = io_files[:20]
        summary["io_top_file"] = io_files[0]
        summary["io_other_file_count"] = max(0, len(io_files) - 1)
        summary["io_other_occurrences"] = sum(
            _count(item.get("count")) for item in io_files[1:]
        )
    blockers = _merge_counted_items(
        contexts, "blocking_threads", "thread_name", "cost"
    )
    if blockers:
        summary["blocking_threads"] = blockers[:10]
        summary["top_blocking_thread"] = blockers[0]
        summary["other_blocking_thread_count"] = max(0, len(blockers) - 1)
    competitors = _merge_counted_items(
        contexts, "high_load_threads", "thread_name", "cpu_load"
    )
    if competitors:
        summary["top_cpu_competitors"] = competitors[:5]
    supplies = []
    for context in contexts:
        target = _optional_float(context.get("target_supply"))
        baseline = _optional_float(context.get("baseline_supply"))
        if target is not None or baseline is not None:
            supplies.append({"target": target, "baseline": baseline})
    if supplies:
        summary["supply_samples"] = supplies[:5]
    binder_calls = []
    for context in contexts:
        item = {
            key: context.get(key)
            for key in ("caller", "server", "transaction", "wait_ms")
            if context.get(key) not in (None, "")
        }
        if item:
            binder_calls.append(item)
    if binder_calls:
        summary["binder_calls"] = binder_calls[:5]
    return {key: value for key, value in summary.items() if value not in (None, "", [], {})}


def _merge_counted_items(
    contexts: Sequence[Mapping[str, Any]],
    field_name: str,
    identity_field: str,
    count_field: str,
) -> List[Dict[str, Any]]:
    merged: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for context in contexts:
        values = context.get(field_name)
        if not isinstance(values, list):
            continue
        for raw in values:
            if not isinstance(raw, Mapping):
                continue
            identity = _text(raw.get(identity_field))
            if not identity:
                continue
            if identity not in merged:
                merged[identity] = dict(raw)
                merged[identity][identity_field] = identity
                merged[identity][count_field] = 0.0
                order.append(identity)
            merged[identity][count_field] = _count(
                merged[identity].get(count_field)
            ) + _count(raw.get(count_field))
            for key, value in raw.items():
                if key not in merged[identity] and value not in (None, "", [], {}):
                    merged[identity][key] = value
    position = {identity: index for index, identity in enumerate(order)}
    return sorted(
        merged.values(),
        key=lambda item: (-_count(item.get(count_field)), position[item[identity_field]]),
    )


def _unique_context_values(
    contexts: Sequence[Mapping[str, Any]], field_name: str, limit: int
) -> List[Any]:
    result: List[Any] = []
    markers = set()
    for context in contexts:
        value = context.get(field_name)
        if value in (None, "", [], {}):
            continue
        marker = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
        if marker in markers:
            continue
        markers.add(marker)
        result.append(value)
        if len(result) >= limit:
            break
    return result


def _function_names_from_info(values: Sequence[Any]) -> List[str]:
    result = []
    for value in values:
        if isinstance(value, str):
            if value and value not in result:
                result.append(value)
            continue
        if not isinstance(value, Mapping):
            continue
        for key in ("function_name", "func_name", "symbol", "name", "full_name"):
            name = _text(value.get(key))
            if name and name not in result:
                result.append(name)
                break
    return result


def _unique(values: Iterable[Any]) -> List[Any]:
    result = []
    for value in values:
        if value not in result:
            result.append(value)
    return result


def _json_mapping(value: Any) -> Dict[str, Any]:
    parsed = _json_value(value)
    return dict(parsed) if isinstance(parsed, Mapping) else {}


def _json_list(value: Any) -> List[Any]:
    parsed = _json_value(value)
    return list(parsed) if isinstance(parsed, list) else []


def _json_value(value: Any) -> Any:
    if isinstance(value, (Mapping, list)):
        return value
    text = _text(value)
    if not text:
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None


def _scenario(row: Mapping[str, Any]) -> Dict[str, str]:
    return {
        key: value
        for key, value in {
            "app_name": _text(row.get("app_name")),
            "test_scene_name": _text(row.get("test_scene_name")),
            "atom_scene_operation": _text(row.get("atom_scene_operation")),
        }.items()
        if value
    }


def _count(value: Any) -> float:
    number = _optional_float(value)
    return max(0.0, number or 0.0)
