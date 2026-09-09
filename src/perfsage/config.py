from __future__ import annotations

import os
import json
from urllib.parse import urlparse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Union


DEFAULT_CONFIG_PATH = Path("config/perfsage.local.json")


@dataclass(frozen=True)
class Settings:
    model_endpoint: str = ""
    model_name: str = "qwen"
    model_api_key: str = ""
    model_timeout_seconds: int = 120
    model_max_tokens: int = 8000
    model_thinking: str = ""
    external_model: bool = False
    runtime_mode: str = "internal"
    internal_model_hosts: tuple = ()
    max_code_anchors: int = 5
    max_source_queries: int = 3
    max_call_graph_queries: int = 3
    max_config_queries: int = 2
    max_source_lines: int = 200
    context_char_budget: int = 30000
    code_index_path: str = ""
    solution_cache_path: str = ""
    max_model_retries: int = 1
    # Quality-first default: two frame/cause proposals leave enough response
    # budget for concrete actions, risks and source-backed code changes.
    model_batch_size: int = 2
    model_concurrency: int = 8
    cpu_concurrency: int = 8
    enable_model_refinement: bool = True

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
            model_concurrency=8,
            cpu_concurrency=8,
            enable_model_refinement=os.getenv("PERFSAGE_ENABLE_MODEL_REFINEMENT", "true").strip().lower() not in {"0", "false", "no", "off"},
        )

    @classmethod
    def from_file(cls, path: Union[str, Path] = DEFAULT_CONFIG_PATH) -> "Settings":
        raw = load_config(path)
        model = raw.get("model") or {}
        workflow = raw.get("workflow") or {}
        api_key = str(model.get("api_key") or "").strip()
        if api_key.startswith("请在这里填写"):
            api_key = ""
        thinking = str(model.get("thinking") or "").strip().lower()
        if thinking not in {"", "enabled", "disabled"}:
            raise ValueError("model.thinking must be enabled or disabled")
        runtime = raw.get("runtime") or {}
        external_model = bool(model.get("external", False))
        settings = cls(
            model_endpoint=str(model.get("endpoint") or "").strip(),
            model_name=str(model.get("name") or "qwen").strip(),
            model_api_key=api_key,
            model_timeout_seconds=int(model.get("timeout_seconds", 120)),
            model_max_tokens=int(model.get("max_tokens", 8000)),
            model_thinking=thinking,
            external_model=external_model,
            runtime_mode=str(runtime.get("mode") or ("external_validation" if external_model else "internal")).strip().lower(),
            internal_model_hosts=tuple(str(value).lower() for value in (runtime.get("internal_model_hosts") or []) if str(value).strip()),
            max_code_anchors=int(workflow.get("max_code_anchors", 5)),
            max_source_queries=int(workflow.get("max_source_queries", 3)),
            max_call_graph_queries=int(workflow.get("max_call_graph_queries", 3)),
            max_config_queries=int(workflow.get("max_config_queries", 2)),
            max_source_lines=int(workflow.get("max_source_lines", 200)),
            context_char_budget=int(workflow.get("context_char_budget", 30000)),
            code_index_path=str(workflow.get("code_index_path") or "").strip(),
            solution_cache_path=str(workflow.get("solution_cache_path") or "").strip(),
            max_model_retries=int(workflow.get("max_model_retries", 1)),
            model_batch_size=max(1, int(workflow.get("model_batch_size", 2))),
            model_concurrency=max(1, int(workflow.get("model_concurrency", 8))),
            cpu_concurrency=max(1, int(workflow.get("cpu_concurrency", 8))),
            enable_model_refinement=bool(workflow.get("enable_model_refinement", True)),
        )
        validate_runtime_settings(settings)
        return settings

    @classmethod
    def load(cls, path: Optional[Union[str, Path]] = None) -> "Settings":
        selected = Path(path) if path is not None else DEFAULT_CONFIG_PATH
        return cls.from_file(selected) if selected.is_file() else cls.from_env()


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
    endpoint = settings.model_endpoint.strip()
    if not endpoint:
        return
    host = (urlparse(endpoint).hostname or "").lower()
    if not host:
        raise ValueError("model.endpoint must be an absolute URL")
    if settings.runtime_mode == "external_validation":
        if not settings.external_model:
            raise ValueError("external_validation mode requires model.external=true")
        return
    if settings.external_model:
        raise ValueError("internal mode must not set model.external=true")
    if not settings.internal_model_hosts:
        raise ValueError("internal mode requires runtime.internal_model_hosts when model.endpoint is configured")
    if host not in settings.internal_model_hosts:
        raise ValueError("internal model endpoint host is not allowlisted")
