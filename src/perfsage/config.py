from __future__ import annotations

import os
import json
import math
from urllib.parse import urlparse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Union


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "perfsage.local.json"


def _project_path(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    path = Path(text)
    return str((path if path.is_absolute() else PROJECT_ROOT / path).resolve())


@dataclass(frozen=True)
class Settings:
    model_endpoint: str = ""
    model_name: str = "qwen"
    model_api_key: str = ""
    model_timeout_seconds: int = 120
    model_max_tokens: int = 8000
    model_thinking: str = ""
    model_apis: tuple = ()
    external_model: bool = False
    runtime_mode: str = "internal"
    internal_model_hosts: tuple = ()
    max_code_anchors: int = 5
    max_source_queries: int = 3
    max_call_graph_queries: int = 3
    max_config_queries: int = 2
    max_source_lines: int = 200
    context_char_budget: int = 30000
    code_roots: tuple = ()
    code_index_path: str = ""
    solution_cache_path: str = ""
    max_model_retries: int = 1
    # Quality-first default: two frame/cause proposals leave enough response
    # budget for concrete actions, risks and source-backed code changes.
    model_batch_size: int = 2
    cpu_concurrency: int = 8
    enable_model_refinement: bool = True
    knowledge_platform: str = "android16"
    trace_query_timeout_seconds: float = 30.0
    trace_query_max_rows: int = 200
    enable_progressive_analysis: bool = False
    progressive_query_batch_size: int = 64
    progressive_engine: str = "legacy"
    progressive_analysis_mode: str = "difference"
    progressive_max_trace_queries: int = 128
    history_enabled: bool = False
    history_database_path: str = ""
    history_selected_dataset_ids: tuple = ()
    history_minimum_comparable_datasets: int = 3
    report_output_path: str = str(PROJECT_ROOT / "outputs" / "perfsage_report.html")
    report_title: str = "codrax分析报告"
    report_context_validation_mode: str = "continue"
    report_state_path: str = ""
    report_recovery_batch_size: int = 32
    jank_threshold_ms: float = 16.6667

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            model_endpoint=os.getenv("PERFSAGE_MODEL_ENDPOINT", ""),
            model_name=os.getenv("PERFSAGE_MODEL_NAME", "qwen"),
            model_api_key=os.getenv("PERFSAGE_MODEL_API_KEY", ""),
            model_timeout_seconds=int(os.getenv("PERFSAGE_MODEL_TIMEOUT", "120")),
            model_max_tokens=int(os.getenv("PERFSAGE_MODEL_MAX_TOKENS", "8000")),
            model_thinking=os.getenv("PERFSAGE_MODEL_THINKING", "").strip().lower(),
            external_model=os.getenv("PERFSAGE_EXTERNAL_MODEL", "").strip().lower()
            in {"1", "true", "yes", "on"},
            runtime_mode=os.getenv("PERFSAGE_RUNTIME_MODE", "internal").strip().lower(),
            internal_model_hosts=tuple(filter(None, os.getenv("PERFSAGE_INTERNAL_MODEL_HOSTS", "").split(","))),
            context_char_budget=int(os.getenv("PERFSAGE_CONTEXT_BUDGET", "30000")),
            code_index_path=os.getenv("PERFSAGE_CODE_INDEX", "").strip(),
            solution_cache_path=os.getenv("PERFSAGE_SOLUTION_CACHE", "").strip(),
            model_batch_size=max(1, int(os.getenv("PERFSAGE_MODEL_BATCH_SIZE", "2"))),
            cpu_concurrency=8,
            enable_model_refinement=os.getenv("PERFSAGE_ENABLE_MODEL_REFINEMENT", "true").strip().lower() not in {"0", "false", "no", "off"},
        )

    @classmethod
    def from_file(cls, path: Union[str, Path] = DEFAULT_CONFIG_PATH) -> "Settings":
        raw = load_config(path)
        model = raw.get("model") or {}
        workflow = raw.get("workflow") or {}
        code_roots = workflow.get("code_roots") or []
        if not isinstance(code_roots, list) or any(not isinstance(value, str) for value in code_roots):
            raise ValueError("workflow.code_roots must be an array of paths")
        api_key = str(model.get("api_key") or "").strip()
        if api_key.startswith("请在这里填写"):
            api_key = ""
        thinking = str(model.get("thinking") or "").strip().lower()
        if thinking not in {"", "enabled", "disabled"}:
            raise ValueError("model.thinking must be enabled or disabled")
        runtime = raw.get("runtime") or {}
        report = raw.get("report") or {}
        progressive = raw.get("progressive_analysis") or {}
        if progressive.get("engine", "legacy") not in {"legacy", "active"}:
            raise ValueError("progressive_analysis.engine must be legacy or active")
        if progressive.get("analysis_mode", "difference") not in {"difference", "optimization"}:
            raise ValueError("progressive_analysis.analysis_mode must be difference or optimization")
        history = progressive.get("history") or {}
        external_model = bool(model.get("external", False))
        raw_apis = model.get("apis") or []
        if not isinstance(raw_apis, list):
            raise ValueError("model.apis must be an array")
        model_apis = []
        for index, item in enumerate(raw_apis, 1):
            if not isinstance(item, dict):
                raise ValueError("model.apis[%d] must be an object" % index)
            slot_key = str(item.get("api_key") or api_key).strip()
            if slot_key.startswith("请在这里填写"):
                slot_key = ""
            slot_thinking = str(item.get("thinking") or thinking).strip().lower()
            if slot_thinking not in {"", "enabled", "disabled"}:
                raise ValueError("model.apis[%d].thinking must be enabled or disabled" % index)
            model_apis.append({
                "endpoint": str(item.get("endpoint") or model.get("endpoint") or "").strip(),
                "name": str(item.get("name") or model.get("name") or "qwen").strip(),
                "api_key": slot_key,
                "timeout_seconds": int(item.get("timeout_seconds", model.get("timeout_seconds", 120))),
                "max_tokens": int(item.get("max_tokens", model.get("max_tokens", 8000))),
                "thinking": slot_thinking,
            })
        settings = cls(
            model_endpoint=str(model.get("endpoint") or "").strip(),
            model_name=str(model.get("name") or "qwen").strip(),
            model_api_key=api_key,
            model_timeout_seconds=int(model.get("timeout_seconds", 120)),
            model_max_tokens=int(model.get("max_tokens", 8000)),
            model_thinking=thinking,
            model_apis=tuple(model_apis),
            external_model=external_model,
            runtime_mode=str(runtime.get("mode") or ("external_validation" if external_model else "internal")).strip().lower(),
            internal_model_hosts=tuple(str(value).lower() for value in (runtime.get("internal_model_hosts") or []) if str(value).strip()),
            max_code_anchors=int(workflow.get("max_code_anchors", 5)),
            max_source_queries=int(workflow.get("max_source_queries", 3)),
            max_call_graph_queries=int(workflow.get("max_call_graph_queries", 3)),
            max_config_queries=int(workflow.get("max_config_queries", 2)),
            max_source_lines=int(workflow.get("max_source_lines", 200)),
            context_char_budget=int(workflow.get("context_char_budget", 30000)),
            code_roots=tuple(_project_path(value) for value in code_roots if value.strip()),
            code_index_path=_project_path(workflow.get("code_index_path")),
            solution_cache_path=_project_path(workflow.get("solution_cache_path")),
            max_model_retries=int(workflow.get("max_model_retries", 1)),
            model_batch_size=max(1, int(workflow.get("model_batch_size", 2))),
            cpu_concurrency=max(1, int(workflow.get("cpu_concurrency", 8))),
            enable_model_refinement=bool(workflow.get("enable_model_refinement", True)),
            knowledge_platform=str(workflow.get("knowledge_platform") or "android16").strip().lower(),
            trace_query_timeout_seconds=float(workflow.get("trace_query_timeout_seconds", 30.0)),
            trace_query_max_rows=max(1, int(workflow.get("trace_query_max_rows", 200))),
            enable_progressive_analysis=bool(progressive.get("enabled", False)),
            progressive_engine=str(progressive.get("engine", "legacy")),
            progressive_analysis_mode=str(progressive.get("analysis_mode", "difference")),
            progressive_max_trace_queries=max(0, int(progressive.get("max_trace_queries", 128))),
            progressive_query_batch_size=max(1, int(progressive.get("trace_query_batch_size", 64))),
            history_enabled=bool(history.get("enabled", False)),
            history_database_path=_project_path(
                history.get("database_path") or "data/history/perfsage-history.sqlite3"
            ),
            history_selected_dataset_ids=tuple(str(value) for value in
                                               (history.get("selected_dataset_ids") or [])),
            history_minimum_comparable_datasets=max(
                1, int(history.get("minimum_comparable_datasets", 3))
            ),
            report_output_path=_project_path(report.get("output_path") or "outputs/perfsage_report.html"),
            report_title=str(report.get("title") or "codrax分析报告"),
            report_context_validation_mode=str(report.get("context_validation_mode", "continue")),
            report_state_path=_project_path(report["state_path"]) if report.get("state_path") else "",
            report_recovery_batch_size=max(1, int(report.get("recovery_batch_size", 32))),
            jank_threshold_ms=float(report.get("jank_threshold_ms", 16.6667)),
        )
        validate_runtime_settings(settings)
        return settings

    @classmethod
    def load(cls, path: Optional[Union[str, Path]] = None) -> "Settings":
        selected = Path(path) if path is not None else DEFAULT_CONFIG_PATH
        return cls.from_file(selected)


def load_config(path: Union[str, Path] = DEFAULT_CONFIG_PATH) -> Dict[str, Any]:
    selected = Path(path)
    try:
        raw = json.loads(selected.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError("PerfSage config file not found: %s" % selected) from exc
    except json.JSONDecodeError as exc:
        raise ValueError("PerfSage config is not valid JSON: %s" % exc) from exc
    if not isinstance(raw, dict):
        raise ValueError("PerfSage config root must be an object")
    return raw


def load_redaction_salt(path: Union[str, Path] = DEFAULT_CONFIG_PATH) -> str:
    raw = load_config(path)
    value = str((raw.get("external_validation") or {}).get("redaction_salt") or "").strip()
    if not value or value.startswith("请填写"):
        raise ValueError("external_validation.redaction_salt must be configured")
    return value


def validate_runtime_settings(settings: Settings) -> None:
    if settings.runtime_mode not in {"internal", "external_validation"}:
        raise ValueError("runtime.mode must be internal or external_validation")
    if not math.isfinite(settings.jank_threshold_ms) or settings.jank_threshold_ms <= 0:
        raise ValueError("report.jank_threshold_ms must be a positive number")
    if settings.knowledge_platform not in {"android16", "harmony"}:
        raise ValueError("workflow.knowledge_platform must be android16 or harmony")
    if not math.isfinite(settings.trace_query_timeout_seconds) or settings.trace_query_timeout_seconds <= 0:
        raise ValueError("workflow.trace_query_timeout_seconds must be a positive number")
    if len(set(settings.code_roots)) != len(settings.code_roots):
        raise ValueError("workflow.code_roots must not contain duplicate paths")
    if len(set(settings.history_selected_dataset_ids)) != len(settings.history_selected_dataset_ids):
        raise ValueError("progressive_analysis.history.selected_dataset_ids must not contain duplicates")
    missing_roots = [root for root in settings.code_roots if not Path(root).is_dir()]
    if missing_roots:
        raise ValueError("workflow.code_roots contains a path that is not an accessible directory")
    if settings.code_roots and not settings.code_index_path:
        raise ValueError("workflow.code_index_path is required when workflow.code_roots is configured")
    if settings.model_apis:
        endpoints = []
        for index, item in enumerate(settings.model_apis, 1):
            endpoint = str(item.get("endpoint") or "").strip()
            if not endpoint:
                raise ValueError("model.apis[%d].endpoint is required" % index)
            endpoints.append(endpoint)
    else:
        endpoints = [settings.model_endpoint.strip()]
    endpoints = [endpoint for endpoint in endpoints if endpoint]
    if not endpoints:
        return
    hosts = []
    for index, endpoint in enumerate(endpoints, 1):
        host = (urlparse(endpoint).hostname or "").lower()
        if not host:
            raise ValueError("model API %d endpoint must be an absolute URL" % index)
        hosts.append(host)
    if settings.runtime_mode == "external_validation":
        if not settings.external_model:
            raise ValueError("external_validation mode requires model.external=true")
        return
    if settings.external_model:
        raise ValueError("internal mode must not set model.external=true")
    if not settings.internal_model_hosts:
        raise ValueError("internal mode requires runtime.internal_model_hosts when model.endpoint is configured")
    if any(host not in settings.internal_model_hosts for host in hosts):
        raise ValueError("internal model endpoint host is not allowlisted")
