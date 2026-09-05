from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Sequence


class ContractValidationError(ValueError):
    """Raised when a production wire-contract payload is invalid."""

    def __init__(self, errors: Sequence[str]):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def validate_perfsage_context(context: Mapping[str, Any]) -> None:
    """Validate a production context and report exact JSON paths.

    2.0 remains read-only compatible. 2.1 is the strict production contract and
    also enforces relationships that JSON Schema cannot express.
    """
    version = str(context.get("schema_version") or "")
    if version == "2.0":
        _validate(context, _load_schema("perfsage-context-v2.0.schema.json"))
        return
    if version != "2.1":
        return
    _validate(context, _load_schema("perfsage-context.schema.json"))
    _validate_v21_semantics(context)


_CONTEXT_FACTS = (
    "frame_func_info",
    "main_thread_blocked_function",
    "io_file",
    "blocking_threads",
    "wakeup_blocking_threads",
    "high_load_threads",
    "phase_name",
)


def _validate_v21_semantics(context: Mapping[str, Any]) -> None:
    errors = []
    causes = list(context.get("root_causes") or [])
    ranks = [cause.get("rank") for cause in causes]
    if ranks != list(range(1, len(causes) + 1)):
        errors.append("$.root_causes: rank must be contiguous and ordered from 1")
    ids = [cause.get("root_cause_id") for cause in causes]
    if len(ids) != len(set(ids)):
        errors.append("$.root_causes: root_cause_id must be unique within one frame")

    for index, cause in enumerate(causes):
        cause_context = cause.get("context") or {}
        cause_path = "$.root_causes[%d].context" % index
        _validate_availability(cause_context, cause_path, errors)
        if cause.get("perfsage_category") == "io_blocking":
            io_files = cause_context.get("io_file")
            io_status = (cause_context.get("availability") or {}).get("io_file")
            if io_status != "available" or not isinstance(io_files, list) or not io_files:
                errors.append(
                    "%s.io_file: io_blocking requires availability=available and at least one file"
                    % cause_path
                )
        if cause.get("perfsage_category") == "cpu_scheduling_delay":
            competitors = cause_context.get("high_load_threads")
            competitor_status = (cause_context.get("availability") or {}).get(
                "high_load_threads"
            )
            if (
                competitor_status != "available"
                or not isinstance(competitors, list)
                or not competitors
            ):
                errors.append(
                    "%s.high_load_threads: cpu_scheduling_delay requires "
                    "availability=available and at least one Top5 CPU thread"
                    % cause_path
                )
        _validate_context_bounds(
            cause_context,
            cause_path,
            float((context.get("frame_metrics") or {}).get("function_cost_ms") or 0),
            errors,
        )
        _validate_d_state_callers(cause_context, cause_path, errors)
    fallback = context.get("fallback_root_cause")
    if isinstance(fallback, Mapping) and isinstance(fallback.get("context"), Mapping):
        _validate_availability(fallback["context"], "$.fallback_root_cause.context", errors)

    mode = context.get("analysis_mode")
    comparison = context.get("comparison") or {}
    matched = comparison.get("matched_status")
    comparison_status = comparison.get("comparison_status")
    baseline = comparison.get("baseline_frame_key")
    if mode == "single_version":
        if matched != "未匹配" or comparison_status != "not_applicable" or baseline is not None:
            errors.append(
                "$.comparison: single_version requires 未匹配/not_applicable and null baseline_frame_key"
            )
    elif matched == "未匹配":
        if comparison_status != "insufficient_data" or baseline is not None:
            errors.append(
                "$.comparison: unmatched version comparison requires insufficient_data and null baseline_frame_key"
            )
    else:
        if comparison_status != "completed" or not isinstance(baseline, Mapping):
            errors.append(
                "$.comparison: matched version comparison requires completed and baseline_frame_key"
            )
        if comparison.get("baseline_cost_ms") is None:
            errors.append("$.comparison.baseline_cost_ms: required for a matched frame")

    target_cost = comparison.get("target_cost_ms")
    frame_metrics = context.get("frame_metrics") or {}
    function_cost = frame_metrics.get("function_cost_ms")
    for name in ("running_ms", "runnable_ms", "sleep_ms", "d_ms", "io_ms"):
        value = frame_metrics.get(name)
        if value is not None and function_cost is not None and float(value) > float(function_cost) + 0.01:
            errors.append("$.frame_metrics.%s: cannot exceed function_cost_ms" % name)
    if target_cost is not None and function_cost is not None and abs(float(target_cost) - float(function_cost)) > 0.001:
        errors.append("$.comparison.target_cost_ms: must equal $.frame_metrics.function_cost_ms")
    baseline_cost = comparison.get("baseline_cost_ms")
    delta = comparison.get("delta_cost_ms")
    if target_cost is not None and baseline_cost is not None and delta is not None:
        expected = float(target_cost) - float(baseline_cost)
        if abs(float(delta) - expected) > 0.01:
            errors.append("$.comparison.delta_cost_ms: must equal target_cost_ms - baseline_cost_ms")
    if errors:
        raise ContractValidationError(errors)


def _validate_availability(value: Mapping[str, Any], path: str, errors: list) -> None:
    availability = value.get("availability") or {}
    for field in _CONTEXT_FACTS:
        status = availability.get(field, "not_extracted")
        present = field in value
        fact = value.get(field)
        non_empty = fact not in (None, "", [], {})
        if status == "available" and not non_empty:
            errors.append("%s.%s: availability=available requires non-empty data" % (path, field))
        elif status == "empty" and (not present or non_empty):
            errors.append("%s.%s: availability=empty requires an explicit empty value" % (path, field))
        elif status in {"unsupported", "not_extracted", "error"} and non_empty:
            errors.append(
                "%s.%s: availability=%s cannot carry data" % (path, field, status)
            )


def _validate_context_bounds(
    value: Mapping[str, Any], path: str, frame_cost_ms: float, errors: list
) -> None:
    if frame_cost_ms <= 0:
        return
    for collection, duration_fields in (
        ("blocking_threads", ("cost", "running_time", "runnable_time", "sleep_time", "d_time", "io_time")),
        ("wakeup_blocking_threads", ("cost", "running_time", "runnable_time", "sleep_time", "d_time", "io_time")),
        ("high_load_threads", ("cpu_load", "running_time")),
        ("frame_func_info", ("running_time", "total_time")),
    ):
        for index, item in enumerate(value.get(collection) or []):
            if not isinstance(item, Mapping):
                continue
            for field in duration_fields:
                duration = item.get(field)
                if duration is not None and float(duration) > frame_cost_ms + 0.01:
                    errors.append(
                        "%s.%s[%d].%s: %.3fms cannot exceed frame %.3fms; check us→ms conversion"
                        % (path, collection, index, field, float(duration), frame_cost_ms)
                    )


def _validate_d_state_callers(value: Mapping[str, Any], path: str, errors: list) -> None:
    for index, thread in enumerate(value.get("blocking_threads") or []):
        if not isinstance(thread, Mapping):
            continue
        d_time = float(thread.get("d_time") or 0)
        other = max(
            float(thread.get(field) or 0)
            for field in ("running_time", "runnable_time", "sleep_time", "io_time")
        )
        if d_time > 0 and d_time >= other and not str(thread.get("caller") or "").strip():
            errors.append(
                "%s.blocking_threads[%d].caller: required when d_time is the longest state; "
                "it must be the lock-holder kernel function"
                % (path, index)
            )


def _validate(instance: Mapping[str, Any], schema: Mapping[str, Any]) -> None:
    try:
        try:
            from jsonschema import Draft202012Validator
        except ImportError:  # jsonschema 3.x used by some existing internal envs
            from jsonschema.validators import Draft7Validator as Draft202012Validator
    except ImportError as exc:  # pragma: no cover - packaging protects this path
        raise ContractValidationError([
            "jsonschema dependency is required for perfsage_context validation"
        ]) from exc
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(instance), key=lambda item: list(item.absolute_path))
    if not errors:
        return
    messages = []
    for error in errors:
        path = "$" + "".join(
            "[%d]" % value if isinstance(value, int) else "." + str(value)
            for value in error.absolute_path
        )
        messages.append("%s: %s" % (path, error.message))
    raise ContractValidationError(messages)


def _load_schema(name: str) -> Mapping[str, Any]:
    root = Path(__file__).resolve().parents[2]
    try:
        return json.loads((root / "contracts" / name).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:  # pragma: no cover - packaging error
        raise ContractValidationError(["cannot load contract schema %s: %s" % (name, exc)]) from exc
