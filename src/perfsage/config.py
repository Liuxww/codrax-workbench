from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    model_endpoint: str = ""
    model_name: str = "qwen"
    model_api_key: str = ""
    model_timeout_seconds: int = 120
    max_code_anchors: int = 5
    max_source_queries: int = 3
    max_call_graph_queries: int = 3
    max_config_queries: int = 2
    max_source_lines: int = 200
    context_char_budget: int = 30000
    max_model_retries: int = 1

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            model_endpoint=os.getenv("PERFSAGE_MODEL_ENDPOINT", ""),
            model_name=os.getenv("PERFSAGE_MODEL_NAME", "qwen"),
            model_api_key=os.getenv("PERFSAGE_MODEL_API_KEY", ""),
            model_timeout_seconds=int(os.getenv("PERFSAGE_MODEL_TIMEOUT", "120")),
            context_char_budget=int(os.getenv("PERFSAGE_CONTEXT_BUDGET", "30000")),
        )

