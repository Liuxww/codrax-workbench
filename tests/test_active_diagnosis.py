import copy
import json
from pathlib import Path

import jsonschema
import pytest

from examples.progressive_trace_provider import DemoProgressiveTraceProvider
from examples.service_generate_e2e_fixture import build_service_generate_inputs
from perfsage.active_diagnosis import ActiveDiagnosisOrchestrator
from perfsage.active_diagnosis_report import render_active_report
from perfsage.diagnosis_orchestrator import DiagnosisInputError


def context():
    full = build_service_generate_inputs(False)["operation_context"]
    first = full["target"]["frames"][0]
    selected = {"analysis": full["analysis"]}
    for side in ("target", "baseline"):
        selected[side] = {name: [r for r in rows if r.get("app_name") == first["app_name"]
                                and r.get("test_scene_name") == first["test_scene_name"]]
                          for name, rows in full[side].items()}
        trace_ids = {r['trace_path_id'] for r in selected[side]['frames']}
        selected[side]['trace_metadata'] = [r for r in full[side]['trace_metadata'] if r['trace_path_id'] in trace_ids]
    return selected


def test_end_to_end_budget_counts_schema_and_report():
    data = context()
    result = ActiveDiagnosisOrchestrator(DemoProgressiveTraceProvider(data), max_trace_queries=24).analyze_test_case(data)
    schema = json.loads((Path(__file__).parents[1] / "contracts/test-case-diagnosis.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(result, schema)
    assert 0 < result["summary"]["trace_query_count"] <= 24
    assert any(c["impact"]["verified_frame_count"] for c in result["issue_cases"])
    for case in result["issue_cases"]:
        impact = case["impact"]
        assert impact["verified_frame_count"] + impact["negative_frame_count"] + impact["unknown_frame_count"] == impact["candidate_frame_count"]
        assert impact["affected_jank_frames"] <= impact["verified_frame_count"]
        if impact["unknown_frame_count"]:
            assert not impact["exact"]
    assert [e["sequence"] for e in result["analysis_trace"]] == list(range(1, len(result["analysis_trace"])+1))
    result["scope"]["app_name"] = "<script>bad()</script>"
    html = render_active_report(result)
    assert "&lt;script&gt;" in html and "<script>bad()" not in html


@pytest.mark.parametrize("baseline_status,complete", [("error", True), ("empty", False), ("not_extracted", False)])
def test_missing_baseline_is_not_zero(baseline_status, complete):
    analyzer = ActiveDiagnosisOrchestrator()
    target = {"status": "available", "complete": True, "features": [
        {"path": ["root", "work"], "thread_role": "main", "total_duration_us": 5000, "count": 1}]}
    analyzer._query = lambda side, *args: target if side == "target" else {"status": baseline_status, "complete": complete}
    assert analyzer._measure("t", "frame_call_tree", {"matches": {"t": {"baseline_frame_key": "b"}}}) == ({}, False)


def test_comparison_is_pairwise_and_thread_role_specific():
    analyzer = ActiveDiagnosisOrchestrator()
    def record(duration, role="main"):
        return {"status": "available", "complete": True, "features": [
            {"path": ["root", "work"], "thread_role": role, "total_duration_us": duration, "count": 3}]}
    records = {("target", "t1"): record(6000), ("baseline", "b1"): record(5900),
               ("target", "t2"): record(6000), ("baseline", "b2"): record(1000)}
    analyzer._query = lambda side, key, *args: records[(side, key)]
    data = {"matches": {"t1": {"baseline_frame_key": "b1"}, "t2": {"baseline_frame_key": "b2"}}}
    assert list(analyzer._measure("t1", "frame_call_tree", data)[0].values()) == [100]
    assert list(analyzer._measure("t2", "frame_call_tree", data)[0].values()) == [5000]
    assert set(analyzer._features(record(1))) != set(analyzer._features(record(1, "render_thread")))


def test_optimization_without_baseline_and_provider_failure():
    data = context()
    data["baseline"] = {}
    result = ActiveDiagnosisOrchestrator(DemoProgressiveTraceProvider(data), analysis_mode="optimization", max_trace_queries=12).analyze_test_case(data)
    assert result["observations"]
    assert all(c["status"] != "confirmed" for c in result["issue_cases"])
    assert result["summary"]["baseline_frame_count"] == 0
    no_provider = ActiveDiagnosisOrchestrator(analysis_mode="optimization").analyze_test_case(data)
    assert no_provider["summary"]["trace_query_count"] == 0
    assert all(not c["impact"]["exact"] for c in no_provider["issue_cases"])


def test_duplicate_identity_has_actionable_path():
    data = context()
    data["target"]["frames"].append(copy.deepcopy(data["target"]["frames"][0]))
    with pytest.raises(DiagnosisInputError, match=r"target.frames\[60\].*duplicate"):
        ActiveDiagnosisOrchestrator().analyze_test_case(data)


def test_service_compatible_wrapper():
    data = context()
    result = ActiveDiagnosisOrchestrator(max_trace_queries=0).analyze(data)
    assert result["schema_version"] == "active_diagnosis_batch/0.1"
    assert result["summary"]["target_frame_count"] == len(data["target"]["frames"])


def test_full_verification_and_query_cache():
    data = context()
    result = ActiveDiagnosisOrchestrator(DemoProgressiveTraceProvider(data), max_trace_queries=500).analyze_test_case(data)
    assert any(c["impact"]["exact"] for c in result["issue_cases"])
    assert result["summary"]["trace_query_count"] <= len(data["target"]["frames"]) * 4
    for case in result["issue_cases"]:
        if case["evidence"]["discriminating_fact"]:
            assert case["impact"]["candidate_frame_count"] == len(data["target"]["frames"])


def test_common_paths_comparable_without_completeness_flag():
    analyzer = ActiveDiagnosisOrchestrator()
    def record(value):
        return {"status": "available", "features": [{"path": ["root", "work"],
            "thread_role": "main", "total_duration_us": value, "count": 1}]}
    analyzer._query = lambda side, *args: record(5000 if side == "target" else 1000)
    values, complete = analyzer._measure("t", "frame_call_tree", {"matches": {"t": {"baseline_frame_key": "b"}}})
    assert list(values.values()) == [4000]
    assert not complete
