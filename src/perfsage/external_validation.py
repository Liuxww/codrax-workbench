from __future__ import annotations

import hashlib
from typing import Any, Dict, Iterable, List, Mapping

from .frame_data import ROOT_CAUSE_SLOTS


class ExternalDataSafetyError(ValueError):
    pass


_CATEGORY_LABELS = {
    "io_blocking": "线程IO阻塞",
    "lock_contention": "锁竞争",
    "synchronous_binder": "同步Binder阻塞",
    "priority_inversion": "线程优先级反转",
    "gc_long_pause": "GC耗时长",
    "cpu_scheduling_delay": "线程CPU调度延迟",
    "phase_high_load": "阶段高负载",
    "jit_compilation": "JIT编译耗时",
    "shader_compilation": "Shader编译耗时",
    "sleep_blocking": "线程等待阻塞",
    "compute_supply_shortage": "计算供给不足",
    "gpu_long_task": "GPU耗时",
}

_FORBIDDEN_KEYS = {
    "trace_url",
    "base_trace_url",
    "codrax_original_answer",
    "codrax_root_causes_json",
    "trace_path",
    "base_trace_path",
    "source_code",
    "code_context",
}

_FORBIDDEN_PREFIXES = (
    "cause_context_json_",
    "io_files_json_",
    "blocking_threads_json_",
    "high_load_threads_json_",
    "wakeup_chain_json_",
    "main_blocked_function_",
    "cause_resource_name_",
)

_SYNTHETIC_ALLOWED_COLUMNS = {
    "perfsage_context",
    "trace_path_id",
    "function_name",
    "matched_trace_path_id",
    "matched_function_name",
    "app_name",
    "test_scene_name",
    "atom_scene_operation",
    "function_cost",
    "matched_function_cost",
    "matched_status",
    "codrax_cause_1",
    "root_cause_id_1",
    "perfsage_category_1",
    "codrax_impact_ms_1",
    "cause_source_1",
    "evidence_1",
    "cause_context_json_1",
    "cause_phase_name_1",
    "cause_resource_name_1",
    "main_blocked_function_1",
    "gc_name_1",
    "gpu_model",
}

_SYNTHETIC_ALLOWED_CONTEXT_KEYS = {
    "thread_name",
    "thread_role",
    "process_name",
    "resource_name",
    "phase_name",
    "main_blocked_function",
    "gc_name",
    "target_supply",
    "baseline_supply",
    "caller",
    "server",
    "transaction",
    "wait_ms",
    "scenario",
    "device_model",
    "gpu_model",
    "io_file",
    "io_files",
    "blocking_threads",
    "high_load_threads",
    "wakeup_blocking_threads",
    "wakeup_chain",
    "call_stack_functions",
}


def sanitize_frame_records_for_external_validation(
    frame_data: Iterable[Mapping[str, Any]], *, salt: str
) -> List[Dict[str, Any]]:
    """Create a deliberately lossy dataset suitable for external model trials.

    This function removes raw evidence, URLs, source identifiers and business
    labels. It is not a substitute for the organization's data-export review.
    """
    if not salt:
        raise ExternalDataSafetyError("a non-empty private salt is required")
    sanitized = []
    for index, raw in enumerate(frame_data):
        row = dict(raw)
        output: Dict[str, Any] = {
            "trace_path_id": _token("trace", row.get("trace_path_id"), salt),
            "function_name": "frame-%04d" % (index + 1),
            "matched_trace_path_id": _token(
                "base", row.get("matched_trace_path_id"), salt
            ),
            "matched_function_name": (
                "base-frame-%04d" % (index + 1)
                if row.get("matched_function_name")
                else ""
            ),
            "app_name": _token("app", row.get("app_name"), salt),
            "test_scene_name": _token("scene", row.get("test_scene_name"), salt),
            "atom_scene_operation": _token(
                "operation", row.get("atom_scene_operation"), salt
            ),
            "function_cost": row.get("function_cost"),
            "matched_function_cost": row.get("matched_function_cost"),
            "matched_status": row.get("matched_status", ""),
        }
        for rank in range(1, ROOT_CAUSE_SLOTS + 1):
            category = str(row.get("perfsage_category_%d" % rank) or "unmapped")
            impact = row.get("codrax_impact_ms_%d" % rank)
            source = str(row.get("cause_source_%d" % rank) or "unknown")
            original_cause = row.get("codrax_cause_%d" % rank)
            if not original_cause:
                continue
            label = _CATEGORY_LABELS.get(category, "已确认性能根因")
            output["codrax_cause_%d" % rank] = label
            output["root_cause_id_%d" % rank] = _token(
                "root-cause", row.get("root_cause_id_%d" % rank), salt
            )
            output["perfsage_category_%d" % rank] = category
            output["codrax_impact_ms_%d" % rank] = impact
            output["cause_source_%d" % rank] = source
            output["evidence_%d" % rank] = (
                "%s；归因耗时%sms；原始证据已为外部验证删除" % (label, impact)
                if impact is not None
                else "%s；原始证据已为外部验证删除" % label
            )
        assert_external_frame_is_safe(output)
        sanitized.append(output)
    return sanitized


def assert_external_frame_is_safe(row: Mapping[str, Any]) -> None:
    present = sorted(_FORBIDDEN_KEYS.intersection(row))
    present.extend(
        key for key in row if any(key.startswith(prefix) for prefix in _FORBIDDEN_PREFIXES)
    )
    if present:
        raise ExternalDataSafetyError(
            "external validation row contains forbidden fields: " + ", ".join(present)
        )
    for key, value in row.items():
        if key.startswith("evidence_") and value and "原始证据已为外部验证删除" not in str(value):
            raise ExternalDataSafetyError("raw evidence must not be exported")


def assert_public_synthetic_frame_is_safe(row: Mapping[str, Any]) -> None:
    """Allow rich context only for the bundled public, fictional evaluation set."""
    unknown = sorted(set(row) - _SYNTHETIC_ALLOWED_COLUMNS)
    if unknown:
        raise ExternalDataSafetyError(
            "synthetic evaluation row contains unapproved columns: " + ", ".join(unknown)
        )
    structured_context = row.get("perfsage_context")
    if isinstance(structured_context, Mapping):
        _assert_public_synthetic_perfsage_context(structured_context)
        return
    for key in ("trace_path_id", "matched_trace_path_id", "app_name"):
        value = str(row.get(key) or "")
        if value and not value.startswith("synthetic-"):
            raise ExternalDataSafetyError(
                "synthetic evaluation identity must start with synthetic-: " + key
            )
    context = row.get("cause_context_json_1") or {}
    if not isinstance(context, Mapping):
        raise ExternalDataSafetyError("synthetic cause_context_json_1 must be an object")
    unknown_context = sorted(set(context) - _SYNTHETIC_ALLOWED_CONTEXT_KEYS)
    if unknown_context:
        raise ExternalDataSafetyError(
            "synthetic context contains unapproved keys: " + ", ".join(unknown_context)
        )
    serialized = str(row).lower()
    for marker in ("trace_url", "base_trace_url", "codrax_original_answer", "source_code"):
        if marker in serialized:
            raise ExternalDataSafetyError(
                "synthetic evaluation row contains forbidden marker: " + marker
            )


def _assert_public_synthetic_perfsage_context(context: Mapping[str, Any]) -> None:
    """Validate the canonical envelope used only by bundled synthetic fixtures.

    Production external validation uses the lossy flat sanitizer.  This branch
    exists so the checked-in fictional fixture can exercise the actual model
    orchestration without weakening the production-data boundary.
    """
    from .contract_validation import ContractValidationError, validate_perfsage_context

    try:
        validate_perfsage_context(dict(context))
    except ContractValidationError as exc:
        raise ExternalDataSafetyError("synthetic perfsage_context is invalid") from exc
    analysis_id = str(context.get("analysis_id") or "")
    frame_key = context.get("frame_key") or {}
    trace_path_id = str(frame_key.get("trace_path_id") or "") if isinstance(frame_key, Mapping) else ""
    if not analysis_id.startswith("synthetic-") or not trace_path_id.startswith("synthetic-"):
        raise ExternalDataSafetyError(
            "synthetic perfsage_context must use synthetic analysis and trace identities"
        )
    serialized = str(context).lower()
    for marker in ("trace_url", "base_trace_url", "codrax_original_answer", "source_code", "code_context"):
        if marker in serialized:
            raise ExternalDataSafetyError(
                "synthetic perfsage_context contains forbidden marker: " + marker
            )


def _token(prefix: str, value: Any, salt: str) -> str:
    if value is None or value == "":
        return ""
    digest = hashlib.sha256((salt + "\x1f" + str(value)).encode("utf-8")).hexdigest()[:10]
    return prefix + "-" + digest
