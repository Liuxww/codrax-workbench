from __future__ import annotations

import os
import json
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
    max_code_anchors: int = 5
    max_source_queries: int = 3
    max_call_graph_queries: int = 3
    max_config_queries: int = 2
    max_source_lines: int = 200
    context_char_budget: int = 30000
    code_index_path: str = ""
    max_model_retries: int = 1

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
            context_char_budget=int(os.getenv("PERFSAGE_CONTEXT_BUDGET", "30000")),
            code_index_path=os.getenv("PERFSAGE_CODE_INDEX", "").strip(),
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
        return cls(
            model_endpoint=str(model.get("endpoint") or "").strip(),
            model_name=str(model.get("name") or "qwen").strip(),
            model_api_key=api_key,
            model_timeout_seconds=int(model.get("timeout_seconds", 120)),
            model_max_tokens=int(model.get("max_tokens", 8000)),
            model_thinking=thinking,
            external_model=bool(model.get("external", False)),
            max_code_anchors=int(workflow.get("max_code_anchors", 5)),
            max_source_queries=int(workflow.get("max_source_queries", 3)),
            max_call_graph_queries=int(workflow.get("max_call_graph_queries", 3)),
            max_config_queries=int(workflow.get("max_config_queries", 2)),
            max_source_lines=int(workflow.get("max_source_lines", 200)),
            context_char_budget=int(workflow.get("context_char_budget", 30000)),
            code_index_path=str(workflow.get("code_index_path") or "").strip(),
            max_model_retries=int(workflow.get("max_model_retries", 1)),
        )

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
