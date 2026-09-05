"""Safe, structured diagnostics for the PerfSage pipeline.

Events intentionally contain only stage/status/counters and normalized reason
codes.  Do not put prompts, model responses, evidence, source snippets, URLs or
internal file paths in these records.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


LOGGER_NAME = "perfsage.pipeline"


def configure_debug_logging(*, debug: bool = False, log_file: Optional[Path] = None) -> None:
    """Configure human-visible structured logs for CLI/integration diagnostics."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.handlers.clear()
    logger.propagate = False
    logger.setLevel(logging.DEBUG if debug else logging.INFO)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

    stream = logging.StreamHandler()
    stream.setFormatter(formatter)
    logger.addHandler(stream)
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(str(log_file), encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)


class PipelineDiagnostics:
    """Collect a small machine-readable trace while emitting safe log events."""

    def __init__(self) -> None:
        self.started = time.perf_counter()
        self.events: List[Dict[str, Any]] = []
        self._logger = logging.getLogger(LOGGER_NAME)

    def event(self, stage: str, status: str, **metrics: Any) -> None:
        event: Dict[str, Any] = {
            "stage": stage,
            "status": status,
            "elapsed_ms": round((time.perf_counter() - self.started) * 1000, 1),
        }
        for key, value in metrics.items():
            if value is not None:
                event[key] = value
        self.events.append(event)
        level = logging.ERROR if status == "failed" else logging.INFO
        self._logger.log(level, json.dumps(event, ensure_ascii=False, sort_keys=True))

    def attach(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        metadata = payload.setdefault("metadata", {})
        metadata["pipeline_diagnostics"] = list(self.events)
        metadata["pipeline_status"] = self.events[-1]["status"] if self.events else "unknown"
        return payload


def model_error_code(exc: BaseException) -> str:
    """Normalize model failures without persisting sensitive exception text."""
    text = str(exc).lower()
    if "timeout" in text or "timed out" in text:
        return "MODEL_TIMEOUT"
    if "empty" in text:
        return "MODEL_EMPTY_RESPONSE"
    if "json" in text:
        return "MODEL_INVALID_JSON"
    if "response shape" in text:
        return "MODEL_INVALID_RESPONSE_SHAPE"
    if "401" in text or "403" in text:
        return "MODEL_AUTH_ERROR"
    if "404" in text:
        return "MODEL_ENDPOINT_NOT_FOUND"
    return "MODEL_CALL_ERROR"
