"""Safe, structured diagnostics for the PerfSage pipeline.

Events intentionally contain only stage/status/counters and normalized reason
codes.  Do not put prompts, model responses, evidence, source snippets, URLs or
internal file paths in these records.
"""

from __future__ import annotations

import json
import logging
import time
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional


LOGGER_NAME = "perfsage.pipeline"


class ConsoleProgressFilter(logging.Filter):
    """Keep failures and bounded progress, without normal per-item chatter."""
    def __init__(self):
        super().__init__()
        self.last = {}
        self.lock = threading.Lock()

    def filter(self, record):
        if record.levelno >= logging.WARNING or record.exc_info:
            return True
        message = record.getMessage()
        try:
            fields = json.loads(message)
            if not isinstance(fields, dict): return False
        except (ValueError, TypeError):
            fields = dict(token.split('=', 1) for token in message.split() if '=' in token)
        status = str(fields.get('status', ''))
        if status in {'failed', 'error', 'rejected', 'blocked', 'timeout', 'invalid', 'partial', 'unsupported'}:
            return True
        stage = str(fields.get('stage', ''))
        if stage == 'case_scheduler' and fields.get('event') in {'started', 'completed'}:
            return True  # One configuration line and one timing/progress summary per case.
        if stage == 'trace_cache' and fields.get('event') in {'configured', 'completed'}:
            return True  # Per-batch cache accounting explains avoided five-minute extractions.
        if stage in {'analysis_focus','operation_investigation','operation_comparison','distribution_analysis','reference_matching','frame_matching','statistics_assessment'} and fields.get('event') == 'completed':
            return True  # One concise selection/deferred summary per case, before extraction.
        # Explicitly requested provider arguments must not be throttled, even
        # for quiet conversion calls. Payload contents are omitted upstream.
        if stage == 'provider_request':
            return True
        event = str(fields.get('event', ''))
        summary = stage in {'case_analysis_progress', 'frame_execution_progress', 'llm_batch_progress', 'report_publish_progress',
                            'startup_trace_progress', 'startup_discovery_progress', 'startup_analysis_progress'}
        if not (summary or event == 'heartbeat' or
                (event == 'progress' and any(k in fields for k in ('rows_processed', 'processed', 'completed')))):
            return False
        if summary and event in {'started', 'completed'}:
            return True
        key = (stage, str(fields.get('run_id', fields.get('scope_id', ''))))
        now = time.monotonic()
        with self.lock:
            if now-self.last.get(key, float('-inf')) < 10:
                return False
            self.last[key] = now
        return True


def configure_debug_logging(*, debug: bool = False, log_file: Optional[Path] = None) -> None:
    """Configure human-visible structured logs for CLI/integration diagnostics."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.handlers.clear()
    # Keep propagation enabled.  The dedicated handler guarantees CLI output,
    # while propagation lets an embedding application, pytest caplog, or a
    # central collector observe the same records.  Root log level/filtering
    # still controls duplication; permanently setting this shared logger to
    # ``propagate=False`` made later tasks silently lose diagnostics.
    logger.propagate = True
    logger.setLevel(logging.DEBUG if debug else logging.INFO)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

    stream = logging.StreamHandler()
    stream.setFormatter(formatter)
    stream.addFilter(ConsoleProgressFilter())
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
        self._lock = threading.RLock()
        self._logger = logging.getLogger(LOGGER_NAME)
        self.run_id = uuid.uuid4().hex[:12]
        self._stage = "workflow_start"
        self._stage_started = self.started
        # Library integrations often leave the root logger at WARNING.
        # Make progress visible even when no CLI logging setup was called.
        if not self._logger.handlers:
            configure_debug_logging()

    @contextmanager
    def monitor(self, interval_seconds: float = 30.0):
        stop = threading.Event()

        def heartbeat():
            while not stop.wait(interval_seconds):
                with self._lock:
                    stage = self._stage
                    stage_elapsed_ms = round(
                        (time.perf_counter() - self._stage_started) * 1000, 1
                    )
                self._logger.info(json.dumps({
                    "run_id": self.run_id, "stage": stage,
                    "status": "running", "event": "heartbeat",
                    "elapsed_ms": round((time.perf_counter() - self.started) * 1000, 1),
                    "stage_elapsed_ms": stage_elapsed_ms,
                }, sort_keys=True))

        worker = threading.Thread(target=heartbeat, daemon=True, name="perfsage-progress")
        worker.start()
        try:
            yield self
        except Exception:
            self.event(self._stage, "failed", reason_code="WORKFLOW_EXCEPTION")
            raise
        finally:
            stop.set()
            worker.join()

    def event(self, stage: str, status: str, **metrics: Any) -> None:
        with self._lock:
            if stage != self._stage or status == "started":
                self._stage = stage
                self._stage_started = time.perf_counter()
            event: Dict[str, Any] = {
                "run_id": self.run_id,
                "stage": stage,
                "status": status,
                "elapsed_ms": round((time.perf_counter() - self.started) * 1000, 1),
            }
            for key, value in metrics.items():
                if value is not None:
                    event[key] = value
            self.events.append(event)
        level = logging.ERROR if status == "failed" else logging.INFO
        # Identifiers and evidence may be retained in local diagnostics but
        # must not leak into shared service logs.
        safe = {key: value for key, value in event.items()
                if key not in {"frame_key", "root_cause_id", "category", "required_fields"}}
        self._logger.log(level, json.dumps(safe, ensure_ascii=False, sort_keys=True))

    def attach(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        metadata = payload.setdefault("metadata", {})
        with self._lock:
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
