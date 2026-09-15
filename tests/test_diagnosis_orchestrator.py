from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from examples.progressive_trace_provider import DemoProgressiveTraceProvider
from examples.service_generate_e2e_fixture import build_service_generate_inputs
from perfsage.diagnosis_orchestrator import DiagnosisInputError, DiagnosisOrchestrator


TABLES = ("operations", "frames", "jank_frames", "events", "trace_metadata")


def one_case():
    full = build_service_generate_inputs(False)["operation_context"]
    first = full["target"]["frames"][0]
    app, scene = first["app_name"], first["test_scene_name"]
    result = {"schema_version": "operation_context/0.1", "analysis": full["analysis"]}
    for side in ("target", "baseline"):
        result[side] = {}
        for table in TABLES:
            result[side][table] = [row for row in full[side][table]
                                   if row.get("app_name") == app and row.get("test_scene_name") == scene]
    return result


class CountingProvider(DemoProgressiveTraceProvider):
    def __init__(self, context):
        super().__init__(context)
        self.queries = []

    def query_batch(self, queries):
        self.queries.extend(queries)
        return super().query_batch(queries)


def test_single_case_active_diagnosis_is_bounded_and_schema_valid():
    context = one_case()
    provider = CountingProvider(context)
    result = DiagnosisOrchestrator(provider).analyze_test_case(context)
    schema = json.loads((Path(__file__).parents[1] / "contracts" /
                         "test-case-diagnosis.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(result, schema)
    assert 0 < len(result["issue_cases"]) <= 3
    assert result["summary"]["model_calls"] == 0
    assert result["data_quality"]["status"] in {"comparable", "limited"}
    assert result["alignment_summary"]["group_count"] > 0
    assert result["alignment_summary"]["matched_frame_count"] > 0
    assert len(provider.queries) <= 3 * 3 * 2
    assert len(provider.queries) < result["summary"]["target_jank_count"] * 2
    assert all(item["impact"]["basis"] == "full_test_case_lightweight_signature_scan"
               for item in result["issue_cases"])
    assert all(len(item["evidence"]["representative_frame_keys"]) <= 3
               for item in result["issue_cases"])
    assert all(item["investigation_status"] in {"selected", "deferred"}
               for item in result["hypotheses"])
    trace = result["analysis_trace"]
    assert [item["sequence"] for item in trace] == list(range(1, len(trace) + 1))
    assert {item["label"] for item in trace}.issuperset({
        "开始帧匹配", "完成帧匹配", "检查输入", "注意到", "提出候选假设", "准备探查", "完成取证", "形成判断",
    })
    assert all(item["next_step"] for item in trace)


def test_multiple_test_cases_are_rejected_instead_of_silently_mixed():
    context = build_service_generate_inputs(False)["operation_context"]
    with pytest.raises(DiagnosisInputError, match="exactly one"):
        DiagnosisOrchestrator().analyze_test_case(context)


def test_without_trace_provider_keeps_hypothesis_but_does_not_fake_evidence():
    context = one_case()
    result = DiagnosisOrchestrator().analyze_test_case(context)
    assert result["summary"]["trace_query_count"] == 0
    assert result["diagnostics"]["retrieval"]["status"] == "not_configured"
    assert all(item["evidence"]["discriminating_fact"] is None
               for item in result["issue_cases"])
