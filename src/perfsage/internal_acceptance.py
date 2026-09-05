from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Sequence

from .contract_validation import validate_perfsage_context


class InternalAcceptanceError(ValueError):
    pass


@dataclass(frozen=True)
class AcceptanceResult:
    stage: int
    checks: Sequence[str]

    def to_dict(self) -> Dict[str, Any]:
        return {"stage": self.stage, "status": "PASS", "checks": list(self.checks)}


def verify_internal_stage(stage: int, artifact_dir: Path) -> AcceptanceResult:
    """Verify black-box artifacts produced by Codax Engineering integration tests."""
    verifiers = {
        0: _verify_stage0,
        1: _verify_stage1,
        2: _verify_stage2,
        3: _verify_stage3,
        4: _verify_stage4,
        5: _verify_stage5,
        6: _verify_stage6,
        7: _verify_stage7,
    }
    if stage not in verifiers:
        raise InternalAcceptanceError("stage must be between 0 and 7")
    path = Path(artifact_dir) / ("stage%d.json" % stage)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise InternalAcceptanceError("missing acceptance artifact: %s" % path) from exc
    except json.JSONDecodeError as exc:
        raise InternalAcceptanceError("invalid acceptance JSON %s: %s" % (path, exc)) from exc
    if not isinstance(payload, Mapping):
        raise InternalAcceptanceError("acceptance artifact root must be an object")
    checks = verifiers[stage](payload)
    return AcceptanceResult(stage, checks)


def _required_cases(payload: Mapping[str, Any], expected: Iterable[str]) -> Dict[str, Mapping[str, Any]]:
    rows = payload.get("cases")
    _assert(isinstance(rows, list), "cases must be an array")
    indexed = {str(row.get("case_id")): row for row in rows if isinstance(row, Mapping)}
    missing = sorted(set(expected).difference(indexed))
    _assert(not missing, "missing cases: %s" % ", ".join(missing))
    return indexed


def _verify_stage0(payload: Mapping[str, Any]) -> List[str]:
    required = {"oss", "codrax", "post_validation", "version_matching", "version_diff", "final_dataframe", "report_generate", "template"}
    points = payload.get("integration_points") or {}
    _assert(isinstance(points, Mapping), "integration_points must be an object")
    _assert(not required.difference(points), "stage0 integration points are incomplete")
    for name in required:
        value = points[name]
        _assert(isinstance(value, Mapping) and value.get("file") and value.get("symbol"), "%s needs real file and symbol" % name)
    _assert(payload.get("code_modified") is False, "stage0 must be read-only")
    return ["real integration points recorded", "read-only inventory confirmed"]


def _verify_stage1(payload: Mapping[str, Any]) -> List[str]:
    cases = _required_cases(payload, {"formal_top3", "empty", "fallback_only", "codrax_validated"})
    for case_id, case in cases.items():
        context = case.get("perfsage_context")
        _assert(isinstance(context, Mapping), "%s missing perfsage_context" % case_id)
        _assert(context.get("schema_version") == "2.1", "%s must use schema_version 2.1" % case_id)
        validate_perfsage_context(dict(context))
    _assert(len(cases["formal_top3"]["perfsage_context"]["root_causes"]) == 3, "formal_top3 must contain three causes")
    _assert(not cases["empty"]["perfsage_context"]["root_causes"], "empty must contain no formal causes")
    fallback = cases["fallback_only"]["perfsage_context"]
    _assert(not fallback["root_causes"] and fallback.get("fallback_root_cause", {}).get("source") == "oss_fallback", "fallback must be separated")
    _assert(any(row.get("source") == "codrax_validated" for row in cases["codrax_validated"]["perfsage_context"]["root_causes"]), "validated Codrax source missing")
    _assert(payload.get("cpu_load_unit") == "ms", "cpu_load must be converted to ms")
    _assert(payload.get("structured_json_precedence") is True, "structured JSON must override flat fields")
    return ["four context cases valid", "source semantics valid", "units and precedence valid"]


def _verify_stage2(payload: Mapping[str, Any]) -> List[str]:
    cases = _required_cases(payload, {"formal_frame", "fallback_frame", "model_timeout", "hierarchy_sort"})
    formal = cases["formal_frame"]
    _assert(formal.get("recommendation_count") == 1, "formal frame must have exactly one recommendation")
    fallback = cases["fallback_frame"]
    _assert(fallback.get("recommendation_count") == 1 and fallback.get("status") == "reference_only", "fallback must have one reference-only recommendation")
    _assert(fallback.get("aggregated") is False and float(fallback.get("benefit_ms", 0)) == 0, "fallback must not aggregate or claim benefit")
    timeout = cases["model_timeout"]
    _assert(timeout.get("recommendation_count") == 1 and timeout.get("generation_source") == "deterministic_pattern", "model timeout must keep deterministic output")
    hierarchy = cases["hierarchy_sort"]
    counts = hierarchy.get("affected_frame_counts") or []
    _assert(counts == sorted(counts, reverse=True), "hierarchy recommendations must sort by affected frame count")
    _assert(payload.get("html_generated") is True and payload.get("browser_console_errors") == 0, "report smoke test failed")
    return ["one frame one recommendation", "fallback isolated", "model fallback stable", "report hierarchy valid"]


def _verify_stage3(payload: Mapping[str, Any]) -> List[str]:
    cases = _required_cases(payload, {"io", "thread_state", "lock", "binder", "function", "render_stage", "dedup"})
    allowed = {"available", "empty", "unsupported", "not_extracted", "error"}
    for case_id, case in cases.items():
        statuses = case.get("statuses") or []
        _assert(statuses and set(statuses).issubset(allowed), "%s has invalid query status" % case_id)
    _assert(cases["dedup"].get("duplicate_query_count", 0) > 0, "dedup case needs duplicate queries")
    _assert(cases["dedup"].get("underlying_call_count") == 1, "duplicate query must execute once")
    _assert(payload.get("batch_query_rounds") == 1, "only one batch query round is allowed")
    _assert(payload.get("empty_is_only_negative") is True, "only empty may mean confirmed absence")
    return ["all query operations covered", "five-state semantics valid", "batch dedup valid"]


def _verify_stage4(payload: Mapping[str, Any]) -> List[str]:
    expected = {"io_blocking", "lock_contention", "synchronous_binder", "priority_inversion", "gc_long_pause", "jit_compilation", "shader_compilation", "sleep_blocking", "cpu_scheduling_delay", "compute_supply_shortage", "phase_high_load", "gpu_long_task"}
    mappings = payload.get("category_mappings") or []
    categories = {row.get("perfsage_category") for row in mappings if isinstance(row, Mapping)}
    _assert(not expected.difference(categories), "not all twelve PerfSage categories are mapped")
    _assert(payload.get("unknown_category_degrades") is True, "unknown category must degrade safely")
    _assert(payload.get("pending_card_used_for_formal_output") is False, "pending cards must not produce formal output")
    _assert(payload.get("verified_card_regression_passed") is True, "verified card regression must pass")
    return ["twelve categories mapped", "unknown degradation valid", "knowledge review gate valid"]


def _verify_stage5(payload: Mapping[str, Any]) -> List[str]:
    cases = payload.get("cases") or []
    _assert(3 <= len(cases) <= 5, "code search needs 3 to 5 anchor cases")
    _assert(all(row.get("result") in {"hit", "not_found", "no_access"} for row in cases), "invalid code-search result")
    for row in cases:
        if row.get("result") == "hit":
            _assert(row.get("source_id") and row.get("relative_path") and row.get("symbol") and isinstance(row.get("line"), int), "hit needs real bounded source location")
        else:
            _assert(not row.get("guessed_path"), "missing code must not have guessed path")
    _assert(payload.get("persistent_index_reused") is True, "persistent index must be reused")
    _assert(payload.get("source_body_exported") is False, "source body must not be exported")
    return ["bounded anchors evaluated", "no guessed locations", "persistent index and confidentiality valid"]


def _verify_stage6(payload: Mapping[str, Any]) -> List[str]:
    cases = _required_cases(payload, {"internal_endpoint", "public_endpoint_rejected", "model_timeout", "manifest_link"})
    _assert(cases["internal_endpoint"].get("allowed") is True, "allowlisted internal endpoint must work")
    _assert(cases["public_endpoint_rejected"].get("rejected_before_send") is True, "public endpoint must be rejected before send")
    _assert(cases["model_timeout"].get("report_generated") is True, "model timeout must not break report")
    _assert(cases["manifest_link"].get("html_manifest_id") == cases["manifest_link"].get("audit_manifest_id"), "HTML and audit manifest ids must match")
    _assert(payload.get("model_calls_per_version", 99) <= 1, "at most one model call per version")
    _assert(payload.get("sensitive_body_in_normal_log") is False, "normal logs must not contain sensitive bodies")
    return ["endpoint isolation valid", "timeout degradation valid", "manifest traceability valid", "log safety valid"]


def _verify_stage7(payload: Mapping[str, Any]) -> List[str]:
    _assert(payload.get("development_frame_count", 0) >= 20, "development set needs at least 20 frames")
    _assert(payload.get("heldout_frame_count", 0) >= 10, "held-out set needs at least 10 frames")
    _assert(payload.get("dataset_overlap_count") == 0, "development and held-out sets must not overlap")
    metrics = payload.get("metrics") or {}
    for key in ("formal_output_rate", "stability_rate", "human_refinable_rate"):
        _assert(isinstance(metrics.get(key), (int, float)) and 0 <= metrics[key] <= 1, "invalid metric: %s" % key)
    _assert(metrics.get("fabricated_fact_count") == 0, "fabricated facts are not allowed")
    _assert(metrics.get("fabricated_source_count") == 0, "fabricated source locations are not allowed")
    _assert(isinstance(payload.get("priority_improvements"), list) and len(payload["priority_improvements"]) <= 3, "at most three priority improvements")
    return ["development and held-out sets isolated", "quality metrics valid", "no fabrication", "next iteration bounded"]


def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise InternalAcceptanceError(message)
