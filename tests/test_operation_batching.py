from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from examples.service_generate_e2e_fixture import build_service_generate_inputs
from perfsage.difference_lens import DifferenceLensAnalyzer
import perfsage.live_operation_acceptance as live_acceptance
from perfsage.live_operation_acceptance import run_live_operation_acceptance
from perfsage.operation_batching import OperationBatchProviderError, analyze_operation_batches
from perfsage.operation_pattern_mining import OperationPatternMiner
from perfsage.quality_gate import TestRunQualityGate
from perfsage.report_service import FrameReportService


class FixtureBatchProvider:
    def __init__(self, context):
        self.context = context
        self.calls = []

    def load_operation_catalog(self):
        return {side: self.context[side]["operations"] for side in ("target", "baseline")}

    def load_test_case_batch(self, *, app_name, test_scene_name,
                             target_trial_ids, baseline_trial_ids):
        self.calls.append((app_name, test_scene_name, tuple(target_trial_ids), tuple(baseline_trial_ids)))
        result = {}
        for side, trials in (("target", set(target_trial_ids)), ("baseline", set(baseline_trial_ids))):
            source = self.context[side]
            selected = {}
            for table in ("frames", "jank_frames", "events"):
                selected[table] = [row for row in source[table]
                                   if row["app_name"] == app_name
                                   and row["test_scene_name"] == test_scene_name
                                   and row["test_scene_trial_id"] in trials]
            trace_ids = {str(row["trace_path_id"]) for row in selected["frames"]}
            selected["trace_metadata"] = [row for row in source["trace_metadata"]
                                          if str(row["trace_path_id"]) in trace_ids]
            result[side] = selected
        return result


def _lens_rows(bundle, scope, lens):
    return [row for row in bundle[scope]["results"] if row["lens"] == lens]


def test_batches_are_driven_by_catalog_and_preserve_trial_boundaries():
    context = build_service_generate_inputs()["operation_context"]
    provider = FixtureBatchProvider(context)
    result = analyze_operation_batches(provider)
    expected_cases = sorted({(row["app_name"], row["test_scene_name"])
                             for row in context["target"]["operations"]})
    assert result["batch_count"] == len(expected_cases)
    assert [(call[0], call[1]) for call in provider.calls] == expected_cases
    assert all(call[2] == call[3] for call in provider.calls)

    monolithic = OperationPatternMiner().analyze(context)
    batched = result["operation_mining_result"]
    assert {row["pair_id"] for row in batched["operation_pair_summaries"]} == {
        row["pair_id"] for row in monolithic["operation_pair_summaries"]
    }
    assert {row["canonical_insight_id"] for row in batched["canonical_insights"]} == {
        row["canonical_insight_id"] for row in monolithic["canonical_insights"]
    }
    expected_quality = TestRunQualityGate().evaluate(context)
    assert result["quality_result"]["overall_status"] == expected_quality["overall_status"]
    assert result["quality_result"]["summary"] == expected_quality["summary"]


def test_batched_version_and_application_lenses_match_monolithic_results():
    context = build_service_generate_inputs()["operation_context"]
    result = analyze_operation_batches(FixtureBatchProvider(context))
    analyzer = DifferenceLensAnalyzer()
    quality = TestRunQualityGate().evaluate(context)
    for scope in ("version", "application"):
        expected = analyzer.analyze(context, scope=scope, quality_result=quality)["results"]
        actual = result["lenses_by_scope"][scope]["results"]
        expected_by_key = {(row["lens"], tuple(row["scope_key"])): row for row in expected}
        actual_by_key = {(row["lens"], tuple(row["scope_key"])): row for row in actual}
        assert set(actual_by_key) == set(expected_by_key)
        for key in expected_by_key:
            assert actual_by_key[key]["target_coverage"] == expected_by_key[key]["target_coverage"]
            assert actual_by_key[key]["baseline_coverage"] == expected_by_key[key]["baseline_coverage"]
            assert actual_by_key[key]["comparison_rows"] == expected_by_key[key]["comparison_rows"]


def test_cross_application_environment_shift_is_preserved_across_batches():
    context = deepcopy(build_service_generate_inputs()["operation_context"])
    for row in context["target"]["frames"]:
        for field in ("running_time", "runnable_time", "sleep_time"):
            row[field] = float(row.get(field) or 0) + 6.0
    expected = TestRunQualityGate().evaluate(context)
    actual = analyze_operation_batches(FixtureBatchProvider(context))["quality_result"]

    def flagged(result):
        return {
            (row["app_name"], row["test_scene_name"], row["test_scene_trial_id"])
            for row in result["trials"]
            if any(reason["code"] == "global_environment_shift" for reason in row["reasons"])
        }

    assert flagged(actual) == flagged(expected)
    assert flagged(actual)


def test_provider_contract_fails_before_analysis_when_catalog_is_fake_or_incomplete():
    class BadProvider:
        def load_operation_catalog(self):
            return {"target": [{"app_name": "x"}], "baseline": [{"app_name": "x"}]}

        def load_test_case_batch(self, **kwargs):
            raise AssertionError("must not load batches after catalog failure")

    try:
        analyze_operation_batches(BadProvider())
    except OperationBatchProviderError as exc:
        assert "missing fields" in str(exc)
    else:
        raise AssertionError("incomplete real operation catalog was accepted")


def test_frame_report_service_accepts_batch_provider_without_full_context(tmp_path):
    inputs = build_service_generate_inputs()
    provider = FixtureBatchProvider(inputs["operation_context"])

    class Workflow:
        def run(self, frames, **kwargs):
            return {"solutions": []}

    output = tmp_path / "batched-report.html"
    service = FrameReportService(output, workflow=Workflow())
    path = service.generate(inputs["frame_df"], operation_context_provider=provider)
    assert path == output
    assert output.exists()
    assert provider.calls
    assert "REPORT_DATA" in output.read_text(encoding="utf-8")


def test_service_rejects_two_operation_input_modes(tmp_path):
    inputs = build_service_generate_inputs()
    service = FrameReportService(tmp_path / "never.html", workflow=object())
    try:
        service.generate(
            inputs["frame_df"], operation_context=inputs["operation_context"],
            operation_context_provider=FixtureBatchProvider(inputs["operation_context"]),
        )
    except ValueError as exc:
        assert "not both" in str(exc)
    else:
        raise AssertionError("two operation input modes were accepted")


def test_live_acceptance_uses_real_batch_provider_factory(monkeypatch):
    context = build_service_generate_inputs()["operation_context"]

    def create_operation_context_provider():
        return FixtureBatchProvider(context)

    module = SimpleNamespace(
        create_operation_context_provider=create_operation_context_provider
    )
    monkeypatch.setattr(live_acceptance.importlib, "import_module", lambda _name: module)
    result = run_live_operation_acceptance(
        module_name="production_adapter",
        engineering_root=Path(__file__).resolve().parents[1],
    )
    assert result["status"] == "PASS"
    assert result["stage"] == "live_operation_batch_contract"
    assert result["batch_count"] > 1
    assert result["source_counts"]["target"]["frames"] == len(context["target"]["frames"])
    assert result["max_batch_counts"]["target_frames"] < len(context["target"]["frames"])
