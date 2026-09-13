"""Live adapter boundary checks; never a certificate of database provenance."""
from __future__ import annotations

import hashlib
import importlib
import inspect
import json
import logging
from pathlib import Path
from typing import Any, Mapping

from .contract_validation import log_contract_issue, validate_perfsage_context
from .frame_data import FrameDataAdapter


class LiveAcceptanceError(ValueError):
    """Only non-sensitive error codes/field locations belong in this exception."""


def _log_consumption_failure(exc, contexts):
    """Report code locations and conflicting input positions, never input values."""
    from .diagnostics import configure_debug_logging
    logger = logging.getLogger("perfsage.pipeline")
    if not logger.handlers:
        configure_debug_logging()
    locations = []
    tb = exc.__traceback__
    while tb is not None:
        # Module paths, source text, exception messages and locals may be sensitive.
        # Only expose line numbers in our own known source files.
        filename = Path(tb.tb_frame.f_code.co_filename)
        if filename.parent == Path(__file__).resolve().parent:
            locations.append({"module": filename.name, "line": tb.tb_lineno})
        tb = tb.tb_next
    event = {
        "stage": "perfsage_consumption", "status": "failed",
        "reason_code": "PERFSAGE_CONSUMPTION_FAILED",
        "exception_type": type(exc).__name__, "code_locations": locations,
        "received_frames": len(contexts),
        "remediation": (
            "先处理同一批日志中的具体 rule_code；若没有具体规则日志，"
            "保留 exception_type/code_locations 并检查 PerfSage 消费层，不要丢帧或填占位值绕过。"
        ),
    }
    logger.error(json.dumps(event, ensure_ascii=False))
    frame_positions = {}
    for position, context in enumerate(contexts):
        key = context.get("frame_key") or {}
        identity = (str(key.get("trace_path_id")), str(key.get("function_name")))
        previous = frame_positions.setdefault(identity, position)
        if previous != position:
            logger.error(json.dumps({
                "stage": "perfsage_consumption", "status": "failed",
                "reason_code": "DUPLICATE_FRAME_KEY",
                "rule_code": "DUPLICATE_FRAME_KEY",
                "context_index": position, "context_number": position + 1,
                "json_path": "$.frame_key",
                "related_context_index": previous,
                "related_context_number": previous + 1,
                "related_json_path": "$.frame_key",
                "expected": "unique trace_path_id + function_name within one input batch",
                "actual_type": "duplicate identity",
                "remediation": (
                    "检查这两条输入的来源行和批次切分；同一帧只能传一次，"
                    "不得通过修改真实 frame_key 或静默删除数据绕过。"
                ),
            }, ensure_ascii=False))
    seen = {}
    for position, context in enumerate(contexts):
        for cause_index, cause in enumerate(context.get("root_causes") or []):
            identity = cause["root_cause_id"]
            category = cause["perfsage_category"]
            previous = seen.setdefault(identity, (category, position, cause_index))
            if category != previous[0]:
                logger.error(json.dumps({
                    "stage": "perfsage_consumption", "status": "failed",
                    "reason_code": "ROOT_CAUSE_CATEGORY_CONFLICT",
                    "rule_code": "ROOT_CAUSE_CATEGORY_CONFLICT",
                    "context_index": position, "context_number": position + 1,
                    "json_path": "$.root_causes[%d].perfsage_category" % cause_index,
                    "related_context_index": previous[1],
                    "related_context_number": previous[1] + 1,
                    "related_json_path": "$.root_causes[%d].perfsage_category" % previous[2],
                    "rule": "The same root_cause_id maps to different perfsage_category values; check source mapping at both positions. Do not overwrite values to bypass validation.",
                    "expected": "one stable perfsage_category for each root_cause_id",
                    "actual_type": "conflicting category mapping",
                    "remediation": "检查两条输入使用的数据库映射；修正真实映射源，不得在 PerfSage 调用前临时覆盖类别。",
                }, ensure_ascii=False))


def _require(condition, code):
    if not condition:
        raise LiveAcceptanceError(code)


def _index(envelope):
    _require(isinstance(envelope, Mapping), "ENVELOPE_REQUIRED")
    _require(set(envelope) == {"contexts"}, "ENVELOPE_FIELDS_INVALID")
    contexts = envelope["contexts"]
    _require(isinstance(contexts, list) and bool(contexts), "REAL_SAMPLE_EMPTY")
    indexed = {}
    for position, context in enumerate(contexts):
        _require(isinstance(context, Mapping), "CONTEXT_REQUIRED:%d" % position)
        if context.get("schema_version") != "2.1":
            log_contract_issue(
                context_index=position,
                json_path="$.schema_version",
                rule_code=(
                    "REQUIRED_FIELD_MISSING"
                    if "schema_version" not in context
                    else "CONST_MISMATCH"
                ),
                rule="live production acceptance requires schema_version 2.1",
                expected="2.1",
                actual_type=(
                    "missing"
                    if "schema_version" not in context
                    else type(context.get("schema_version")).__name__
                ),
            )
            raise LiveAcceptanceError("SCHEMA_VERSION_REQUIRED:%d" % position)
        try:
            validate_perfsage_context(context, context_index=position)
        except Exception:
            # Schema errors can contain internal values: do not export them.
            raise LiveAcceptanceError("CONTEXT_INVALID:%d" % position) from None
        key = context["frame_key"]
        identity = (str(key["trace_path_id"]), str(key["function_name"]))
        _require(identity not in indexed, "DUPLICATE_FRAME:%d" % position)
        indexed[identity] = context
    return indexed


def verify_live_payload(actual, expected=None):
    """Compare all fields, independent of frame ordering, then consume via PerfSage."""
    received = _index(actual)
    if expected is not None:
        wanted = _index(expected)
        _require(set(wanted) == set(received), "FRAME_SET_MISMATCH")
        for position, key in enumerate(wanted):
            _require(wanted[key] == received[key], "FRAME_CONTENT_MISMATCH:%d" % position)
    try:
        analysis = FrameDataAdapter().build([
            {"perfsage_context": context} for context in received.values()
        ])
    except Exception as exc:
        _log_consumption_failure(exc, list(received.values()))
        raise LiveAcceptanceError("PERFSAGE_CONSUMPTION_FAILED") from None
    _require(len(analysis.frames) == len(received), "CONSUMED_FRAME_COUNT_MISMATCH")
    return {"status": "PASS", "stage": "live_frame_contract",
            "received_frames": len(received), "consumed_frames": len(analysis.frames),
            "scope": "adapter_boundary_only", "source_comparison_performed": expected is not None, "provenance_requires_human_review": True}


def run_live_acceptance(*, module_name, engineering_root):
    """Invoke a current-run adapter. No snapshot, task ID, storage or model."""
    try:
        module = importlib.import_module(module_name)
        provider = getattr(module, "fetch_frame_contexts")
        source = Path(inspect.getsourcefile(provider)).resolve()
        source.relative_to(Path(engineering_root).resolve())
    except Exception:
        raise LiveAcceptanceError("PROVIDER_NOT_IN_ENGINEERING") from None
    parameters = list(inspect.signature(provider).parameters.values())
    _require(not parameters, "PROVIDER_SIGNATURE_MISMATCH")
    _require(not inspect.iscoroutinefunction(provider), "SYNC_PROVIDER_REQUIRED")
    try:
        actual = provider()
    except Exception:
        raise LiveAcceptanceError("PROVIDER_CALL_FAILED") from None
    result = verify_live_payload(actual)
    result["provider_source_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    return result
