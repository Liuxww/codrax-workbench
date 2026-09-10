"""Strict wire contracts for cross-scope system insight mining.

These validators intentionally sit before quality gates and algorithms.  They
make field/units/identity errors observable before a report or an LLM can hide
them behind empty output.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Mapping, Sequence


class CrossScopeContractError(ValueError):
    """Raised when cross-scope input or output violates its wire contract."""

    def __init__(self, errors: Sequence[str]):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def normalize_cross_scope_input(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Create an algorithm view from the one external operation_context.

    DataFrames remain the production transport.  Cross-scope algorithms use a
    record-list view so the caller never has to construct a second payload.
    """
    if not isinstance(payload, Mapping):
        raise CrossScopeContractError(["$: must be an object"])
    result: Dict[str, Any] = {
        "schema_version": str(payload.get("schema_version") or ""),
        "analysis": dict(payload.get("analysis") or {}),
    }
    for side_name in ("target", "baseline"):
        side = payload.get(side_name) or {}
        result[side_name] = {}
        for table in ("operations", "frames", "jank_frames", "events", "trace_metadata"):
            value = side.get(table, []) if isinstance(side, Mapping) else []
            if hasattr(value, "to_dict"):
                value = value.to_dict("records")
            result[side_name][table] = [dict(row) for row in (value or [])]
    return result


def validate_cross_scope_input(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Validate target/baseline raw facts before any cross-scope computation."""
    payload = normalize_cross_scope_input(payload)
    _validate(payload, "cross-scope-input.schema.json")
    errors = []
    for side_name in ("target", "baseline"):
        side = payload.get(side_name) or {}
        operations = list(side.get("operations") or [])
        frames = list(side.get("frames") or [])
        jank_frames = list(side.get("jank_frames") or [])
        events = list(side.get("events") or [])
        operation_keys = [_operation_key(item) for item in operations]
        if len(operation_keys) != len(set(operation_keys)):
            errors.append("$.%s.operations: duplicate operation pairing key" % side_name)
        frame_keys = {_frame_key(item) for item in frames}
        for index, item in enumerate(jank_frames):
            if _frame_key(item) not in frame_keys:
                errors.append(
                    "$.%s.jank_frames[%d]: official jank key cannot be found in frames" % (side_name, index)
                )
        for index, event in enumerate(events):
            if float(event["end_timestamp"]) < float(event["timestamp"]):
                errors.append("$.%s.events[%d]: end_timestamp cannot precede timestamp" % (side_name, index))
    if errors:
        raise CrossScopeContractError(errors)
    return payload


def validate_difference_lens_result(payload: Mapping[str, Any]) -> None:
    """Validate a portable DifferenceLens result and its coverage arithmetic."""
    _validate(payload, "difference-lens-result.schema.json")
    errors = []
    for field in ("target_coverage", "baseline_coverage"):
        coverage = payload[field]
        if int(coverage["available_count"]) > int(coverage["total_count"]):
            errors.append("$.%s.available_count: cannot exceed total_count" % field)
    if errors:
        raise CrossScopeContractError(errors)


def validate_insight_card(payload: Mapping[str, Any]) -> None:
    """Reject unclosed or misleading insight-to-recommendation results."""
    _validate(payload, "insight-card.schema.json")
    level = payload["recommendation_level"]
    recommendation = payload["recommendation"]
    request = payload["next_evidence_request"]
    errors = []
    if level in {"direct", "conditional"} and not isinstance(recommendation, Mapping):
        errors.append("$.recommendation: required for direct or conditional insight")
    if level == "oss_query" and not isinstance(request, Mapping):
        errors.append("$.next_evidence_request: required for oss_query insight")
    if level == "exploration_clue" and recommendation is not None:
        errors.append("$.recommendation: exploration_clue cannot be an optimization recommendation")
    if payload["data_quality"] == "invalid" and level in {"direct", "conditional"}:
        errors.append("$.recommendation_level: invalid data cannot create a business optimization recommendation")
    if payload["causal_claim"] and not payload["mechanism_candidates"]:
        errors.append("$.mechanism_candidates: causal_claim requires at least one mechanism candidate")
    if errors:
        raise CrossScopeContractError(errors)


def validate_oss_fact_request(payload: Mapping[str, Any]) -> None:
    """Validate an OSS query that can genuinely change a recommendation branch."""
    _validate(payload, "oss-fact-request.schema.json")
    if float(payload["end_time"]) <= float(payload["start_time"]):
        raise CrossScopeContractError(["$.end_time: must be greater than $.start_time"])


def _operation_key(value: Mapping[str, Any]) -> tuple:
    return tuple(value[name] for name in (
        "app_name", "test_scene_name", "test_scene_trial_id", "operation_ordinal",
    ))


def _frame_key(value: Mapping[str, Any]) -> tuple:
    return (str(value["trace_path_id"]), str(value["function_name"]))


def _validate(instance: Mapping[str, Any], schema_name: str) -> None:
    if not isinstance(instance, Mapping):
        raise CrossScopeContractError(["$: must be an object"])
    try:
        try:
            from jsonschema import Draft202012Validator
        except ImportError:  # compatibility with older internal environments
            from jsonschema.validators import Draft7Validator as Draft202012Validator
    except ImportError as exc:  # pragma: no cover - packaging protects this path
        raise CrossScopeContractError(["jsonschema dependency is required for contract validation"]) from exc
    schema = _load_schema(schema_name)
    validator = Draft202012Validator(schema)
    raw_errors = sorted(validator.iter_errors(instance), key=lambda item: list(item.absolute_path))
    if not raw_errors:
        return
    messages = []
    for error in raw_errors:
        path = "$" + "".join(
            "[%d]" % part if isinstance(part, int) else "." + str(part)
            for part in error.absolute_path
        )
        messages.append("%s: %s" % (path, error.message))
    raise CrossScopeContractError(messages)


def _load_schema(name: str) -> Mapping[str, Any]:
    root = Path(__file__).resolve().parents[2]
    try:
        return json.loads((root / "contracts" / name).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:  # pragma: no cover - packaging error
        raise CrossScopeContractError(["cannot load contract schema %s: %s" % (name, exc)]) from exc
