"""Live gate for the two real providers required by progressive diagnosis."""
from __future__ import annotations

import hashlib
import importlib
import inspect
import json
import logging
from pathlib import Path
from typing import Any, Dict, Mapping

import jsonschema

from .cross_frame_diagnosis import ProgressiveCrossFrameAnalyzer
from .operation_batching import _case_key, _records, _validate_catalog


LOGGER = logging.getLogger("perfsage.pipeline")
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class ProgressiveAcceptanceError(ValueError):
    pass


def _fail(code: str, remediation: str, **details: Any) -> None:
    payload = {"stage": "progressive_live_acceptance", "status": "failed",
               "reason_code": code, "remediation": remediation, **details}
    LOGGER.error(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    raise ProgressiveAcceptanceError(code)


def _factory(module: Any, name: str, root: Path):
    value = getattr(module, name, None)
    if not callable(value):
        _fail("%s_NOT_FOUND" % name.upper(), "在真实适配模块中实现零参数工厂 %s()" % name)
    if inspect.signature(value).parameters or inspect.iscoroutinefunction(value):
        _fail("%s_SIGNATURE_INVALID" % name.upper(), "%s 必须是同步零参数工厂" % name)
    try:
        source = Path(inspect.getsourcefile(value)).resolve()
        source.relative_to(root.resolve())
    except Exception:
        _fail("%s_OUTSIDE_ENGINEERING" % name.upper(), "工厂必须定义在指定内部工程目录中")
    try:
        return value(), source
    except Exception:
        _fail("%s_CALL_FAILED" % name.upper(), "检查工厂依赖和本地配置；不得返回演示Provider" % name)


def run_progressive_live_acceptance(*, module_name: str, engineering_root: Path) -> Dict[str, Any]:
    try:
        module = importlib.import_module(module_name)
    except Exception:
        _fail("ADAPTER_MODULE_IMPORT_FAILED", "检查 --module 和 PYTHONPATH")
    operation_provider, operation_source = _factory(
        module, "create_operation_context_provider", Path(engineering_root)
    )
    trace_provider, trace_source = _factory(
        module, "create_trace_context_provider", Path(engineering_root)
    )
    capabilities = set(trace_provider.capabilities())
    missing = sorted({"frame_call_tree", "frame_wakeup_tree"} - capabilities)
    if missing:
        _fail("TRACE_CAPABILITY_MISSING", "Trace Provider capabilities() 补齐同名事实类型",
              missing_capabilities=missing)

    try:
        catalog = operation_provider.load_operation_catalog()
        target_ops = _records(catalog.get("target"), "catalog.target")
        baseline_ops = _records(catalog.get("baseline"), "catalog.baseline")
        _validate_catalog(target_ops, "target")
        _validate_catalog(baseline_ops, "baseline")
    except Exception as exc:
        _fail("OPERATION_CATALOG_INVALID", "先通过操作Provider目录门禁",
              detail_type=type(exc).__name__)
    target_cases = {}
    baseline_cases = {}
    for row in target_ops:
        target_cases.setdefault(_case_key(row), []).append(row)
    for row in baseline_ops:
        baseline_cases.setdefault(_case_key(row), []).append(row)
    chosen = None
    checked_batches = 0
    for case_key in sorted(set(target_cases) & set(baseline_cases)):
        checked_batches += 1
        target_trials = sorted({row["test_scene_trial_id"] for row in target_cases[case_key]}, key=str)
        baseline_trials = sorted({row["test_scene_trial_id"] for row in baseline_cases[case_key]}, key=str)
        try:
            raw = operation_provider.load_test_case_batch(
                app_name=case_key[0], test_scene_name=case_key[1],
                target_trial_ids=target_trials, baseline_trial_ids=baseline_trials,
            )
        except Exception:
            _fail("OPERATION_BATCH_QUERY_FAILED", "检查 load_test_case_batch 的真实查询与参数过滤")
        target_jank = _records((raw.get("target") or {}).get("jank_frames", []), "target.jank_frames")
        if target_jank:
            chosen = {"schema_version": "operation_context/0.1",
                      "analysis": {"pipeline_type": "android_app"}}
            for side, operations in (("target", target_cases[case_key]),
                                     ("baseline", baseline_cases[case_key])):
                source = raw.get(side) or {}
                chosen[side] = {"operations": operations}
                for table in ("frames", "jank_frames", "events", "trace_metadata"):
                    chosen[side][table] = _records(source.get(table, []), "%s.%s" % (side, table))
            break
    if chosen is None:
        _fail("REAL_JANK_BATCH_NOT_FOUND", "选择至少包含一个真实目标丢帧的用例数据运行门禁",
              checked_batch_count=checked_batches)
    try:
        schema = json.loads(
            (PROJECT_ROOT / "contracts" / "operation-context.schema.json").read_text(
                encoding="utf-8"
            )
        )
        jsonschema.validate(chosen, schema)
    except jsonschema.ValidationError as exc:
        field_path = ".".join(str(value) for value in exc.absolute_path)
        _fail(
            "OPERATION_CONTEXT_SCHEMA_INVALID",
            "按 contracts/operation-context.schema.json 修正真实DataFrame字段；不要填固定值或空值",
            field_path=field_path or "<root>",
            validation_rule=exc.validator,
        )
    try:
        result = ProgressiveCrossFrameAnalyzer(trace_provider).analyze(chosen)
    except Exception as exc:
        diagnostic = exc.diagnostic() if hasattr(exc, "diagnostic") else {}
        _fail("PROGRESSIVE_CONSUMPTION_FAILED", "根据控制台中首个失败阶段修正真实Provider返回",
              detail_type=type(exc).__name__, provider_diagnostic=diagnostic)
    status_counts = ((result.get("diagnostics") or {}).get("status_counts") or {})
    if int(status_counts.get("available", 0)) < 2:
        _fail("REAL_TRACE_FACTS_NOT_CONSUMED", "至少一个真实丢帧必须成功返回调用树和唤醒树",
              status_counts=status_counts)
    return {
        "status": "PASS", "stage": "progressive_live_acceptance",
        "checked_batch_count": checked_batches,
        "target_jank_count": result["summary"]["target_jank_count"],
        "aligned_target_jank_count": result["summary"]["aligned_target_jank_count"],
        "issue_case_count": result["summary"]["issue_case_count"],
        "trace_status_counts": status_counts,
        "operation_provider_source_sha256": hashlib.sha256(operation_source.read_bytes()).hexdigest(),
        "trace_provider_source_sha256": hashlib.sha256(trace_source.read_bytes()).hexdigest(),
        "uses_real_provider_factories": True,
    }
