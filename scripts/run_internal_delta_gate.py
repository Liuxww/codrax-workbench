"""Run one incremental Codax Engineering adaptation gate.

This runner deliberately reuses existing PerfSage tests instead of growing the
full regression suite.  An optional artifact is produced by tests that invoke
the *real* internal production entry point; it is checked here as a second,
cross-repository acceptance layer.
"""

from __future__ import annotations

import argparse
import json
import sys
import unittest
from pathlib import Path
from typing import Any, Mapping


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
TESTS = ROOT / "tests"
sys.path.insert(0, str(SRC))


GATE_TESTS = {
    "D0": ("test_internal_acceptance.py",),
    "D1": ("test_contract_v21.py", "test_frame_data.py"),
    "D2": ("test_expert_playbooks.py",),
    "D3": ("test_solution_mining.py", "test_model.py"),
    "D4": ("test_code_workspace.py",),
    "D5": ("test_report_integration.py", "test_reporting.py"),
    "D6": ("test_internal_acceptance.py", "test_model.py"),
    "D7": ("test_case_extraction.py",),
}

CATEGORIES = {
    "priority_inversion",
    "cpu_scheduling_delay",
    "shader_compilation",
    "gc_long_pause",
    "jit_compilation",
    "compute_supply_shortage",
    "phase_high_load",
    "gpu_long_task",
    "synchronous_binder",
    "sleep_blocking",
    "lock_contention",
    "io_blocking",
}


class ArtifactError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ArtifactError(message)


def _named_cases(data: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    cases = data.get("cases")
    _require(isinstance(cases, list), "artifact.cases must be a list")
    result: dict[str, Mapping[str, Any]] = {}
    for item in cases:
        _require(isinstance(item, Mapping), "every case must be an object")
        name = str(item.get("name") or item.get("category") or "")
        _require(bool(name), "every case needs name or category")
        result[name] = item
    return result


def validate_artifact(gate: str, data: Mapping[str, Any]) -> None:
    _require(data.get("gate") == gate, f"artifact.gate must equal {gate}")
    _require(data.get("production_entry_invoked") is True, "tests must invoke the real production entry")
    _require(data.get("synthetic_data_only") is True, "acceptance artifact must contain synthetic data only")

    if gate == "D0":
        _require(data.get("baseline_commit") == "615dd65", "baseline_commit must be 615dd65")
        _require(data.get("sibling_layout") is True, "PerfSage and Codax Engineering must use sibling layout")
        _require(data.get("code_modified") is False, "D0 is inventory-only and must not modify production code")
        _require(bool(data.get("production_entry")), "production_entry is required")
    elif gate == "D1":
        cases = _named_cases(data)
        _require({"rule_confirmed", "codrax_validated", "empty", "three_causes"} <= cases.keys(), "D1 needs four contract cases")
        _require(data.get("cpu_load_unit") == "ms", "cpu_load must be converted from us to ms")
        _require(data.get("one_context_per_cause") is True, "each root cause needs an independent context")
        _require(data.get("legacy_aliases_emitted") is False, "do not emit legacy aliases")
    elif gate == "D2":
        cases = _named_cases(data)
        _require(CATEGORIES <= set(cases), "D2 must cover all 12 categories")
        for category in CATEGORIES:
            item = cases[category]
            _require(bool(item.get("branch_id")), f"{category}: branch_id missing")
            _require(item.get("recommendation_non_generic") is True, f"{category}: generic recommendation rejected")
            _require(int(item.get("reference_count", 0)) >= 1, f"{category}: reference missing")
    elif gate == "D3":
        cases = _named_cases(data)
        required = {"model_disabled", "timeout", "invalid_json", "empty_response"}
        _require(required <= cases.keys(), "D3 needs all fallback cases")
        for name in required:
            item = cases[name]
            _require(item.get("report_generated") is True, f"{name}: report not generated")
            _require(item.get("one_recommendation_per_frame") is True, f"{name}: frame recommendation count is not one")
        _require(int(data.get("max_model_calls_per_version", 99)) <= 1, "initial integration allows at most one model call per version")
    elif gate == "D4":
        cases = _named_cases(data)
        _require({"hit", "not_found", "no_access"} <= cases.keys(), "D4 needs hit/not_found/no_access")
        _require(cases["hit"].get("real_path_and_symbol") is True, "code hit needs a real path and symbol")
        _require(cases["not_found"].get("fabricated_source") is False, "not_found must not fabricate source")
        _require(cases["no_access"].get("fabricated_source") is False, "no_access must not fabricate source")
        _require(data.get("index_reused") is True, "persistent code index must be reused")
        _require(data.get("tests_and_generated_skipped") is True, "index must skip tests/generated trees")
    elif gate == "D5":
        _require(data.get("html_generated") is True, "HTML report was not generated")
        _require(int(data.get("browser_console_errors", 1)) == 0, "browser console has errors")
        _require(data.get("frame_recommendation_below_analysis") is True, "frame recommendation placement is wrong")
        _require(data.get("reference_materials_visible") is True, "reference materials are not visible")
        _require(data.get("aggregate_sorted_by_affected_frames") is True, "aggregate recommendation order is wrong")
    elif gate == "D6":
        stages = set(data.get("diagnostic_stages") or [])
        required = {"input_contract", "candidate_aggregation", "llm_call", "llm_validation", "workflow_complete"}
        _require(required <= stages, "required diagnostic stages are missing")
        _require(data.get("sensitive_payload_logged") is False, "diagnostics must not log sensitive payloads")
        _require(data.get("external_endpoint_used_for_internal_data") is False, "internal data must not reach public endpoints")
        _require(bool(data.get("fallback_reason_code")), "fallback reason code is required")
    elif gate == "D7":
        _require(data.get("external_only") is True, "research radar must remain an external/offline capability")
        _require(data.get("runtime_imports_research_radar") is False, "report runtime must not update research radar")
        _require(int(data.get("candidate_count", 0)) >= 3, "at least three seed candidates are required")
        _require(data.get("exact_quote_all") is True, "paper ideas must retain exact abstract quotes")
        _require(data.get("never_auto_promote_all") is True, "research candidates must never auto-promote")
    elif gate == "D8":
        _require(int(data.get("held_out_case_count", 0)) >= 10, "D8 needs at least ten held-out cases")
        _require(int(data.get("hallucinated_fact_count", 1)) == 0, "hallucinated facts found")
        _require(int(data.get("fabricated_source_count", 1)) == 0, "fabricated sources found")
        _require(data.get("all_previous_gates_passed") is True, "D0-D7 have not all passed")
        _require(data.get("internal_full_regression_passed") is True, "internal full regression failed")
    else:
        raise ArtifactError(f"unknown gate: {gate}")


def build_suite(gate: str) -> unittest.TestSuite:
    loader = unittest.TestLoader()
    if gate == "D8":
        return loader.discover(str(TESTS), pattern="test_*.py")
    suite = unittest.TestSuite()
    for pattern in GATE_TESTS[gate]:
        suite.addTests(loader.discover(str(TESTS), pattern=pattern))
    return suite


def main() -> int:
    parser = argparse.ArgumentParser(description="Run one PerfSage incremental internal-adaptation gate")
    parser.add_argument("--gate", required=True, choices=[f"D{i}" for i in range(9)])
    parser.add_argument("--artifact", type=Path, help="JSON emitted by internal production-path tests")
    parser.add_argument("--tests-only", action="store_true", help="skip cross-repository artifact validation")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    suite = build_suite(args.gate)
    print(f"PerfSage {args.gate}: {suite.countTestCases()} existing tests", flush=True)
    result = unittest.TextTestRunner(verbosity=2 if args.verbose else 1).run(suite)
    if not result.wasSuccessful():
        return 1
    if args.tests_only:
        print(f"{args.gate} PerfSage tests PASS (artifact check skipped)")
        return 0
    if args.artifact is None or not args.artifact.is_file():
        print("FAIL: --artifact must point to the internal production-path acceptance JSON", file=sys.stderr)
        return 2
    try:
        data = json.loads(args.artifact.read_text(encoding="utf-8"))
        _require(isinstance(data, Mapping), "artifact root must be an object")
        validate_artifact(args.gate, data)
    except (OSError, json.JSONDecodeError, ArtifactError, TypeError, ValueError) as exc:
        print(f"FAIL: {args.gate} artifact rejected: {exc}", file=sys.stderr)
        return 2
    print(f"{args.gate} PASS: PerfSage tests + internal production-path artifact")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
