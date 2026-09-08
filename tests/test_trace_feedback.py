import unittest

from perfsage.frame_data import CauseAggregate
from perfsage.config import Settings
from perfsage.model import MockModelClient
from perfsage.report_service import build_report_data
from perfsage.solution_mining import SolutionMiningWorkflow
from perfsage.trace_context import TraceQueryResult
from perfsage.trace_feedback import enrich_trace_facts


def candidate(category="phase_high_load", context=None):
    return CauseAggregate(
        "trace::UI_Measure", "ROOT-MEASURE", 1, "UI_Measure阶段高负载",
        category, ["rule_confirmed"], "frame", "trace::UI_Measure",
        1, 1, 1, 1, 7.0, 7.0, ["trace::UI_Measure"],
        ["UI_Measure耗时7ms（影响时差7ms）"], context or {"phase_names": ["UI_Measure"]},
    )


class Provider:
    def __init__(self, status="available", facts=None, coverage=None):
        self.status = status
        self.facts = facts or []
        self.coverage = coverage or {}
        self.calls = []

    def capabilities(self):
        return ["function_aggregate", "io_file"]

    def query_batch(self, queries):
        self.calls.append(list(queries))
        return [TraceQueryResult(
            query.query_id, self.status, self.facts,
            coverage=self.coverage, source={"kind": "trace", "extractor": "fixture"},
        ) for query in queries]


class TraceFeedbackTest(unittest.TestCase):
    def test_measure_fact_changes_selected_intervention(self):
        provider = Provider(facts=[
            {"function_name": "android.view.View.requestLayout", "total_time": 4.5,
             "running_time": 3.8, "count": 4}
        ], coverage={"complete": True, "scope": "frame_measure"})
        enriched, audit = enrich_trace_facts([candidate()], provider)
        self.assertEqual(1, len(provider.calls))
        self.assertEqual(1, audit["query_count"])
        self.assertEqual("phase-measure-object-unknown", audit["decision_changes"][0]["before"]["intervention_id"])
        self.assertEqual("phase-measure-known-repeat", audit["decision_changes"][0]["after"]["intervention_id"])
        self.assertEqual("android.view.View.requestLayout", enriched[0].context_summary["frame_function_names"][0])

    def test_incomplete_empty_is_not_treated_as_negative_fact(self):
        enriched, audit = enrich_trace_facts([candidate()], Provider(status="empty"))
        self.assertEqual({"error": 1}, audit["status_counts"])
        self.assertNotIn("trace_confirmed_empty", enriched[0].context_summary)

    def test_io_operation_fact_changes_inspection_to_read_action(self):
        value = candidate("io_blocking", {
            "io_files": [{"path": "/data/user/0/demo/blob.bin", "count": 3}],
            "io_top_file": {"path": "/data/user/0/demo/blob.bin", "count": 3},
            "top_blocking_thread": {"thread_name": "main", "io_time": 5.0},
        })
        provider = Provider(facts=[{
            "path": "/data/user/0/demo/blob.bin", "operation": "read",
            "count": 3, "duration_ms": 5.0,
        }], coverage={"complete": True})
        enriched, audit = enrich_trace_facts([value], provider)
        self.assertEqual("io-read-write-semantics-unknown", audit["decision_changes"][0]["before"]["intervention_id"])
        self.assertEqual("io-versioned-read-snapshot", audit["decision_changes"][0]["after"]["intervention_id"])
        self.assertEqual("read", enriched[0].context_summary["io_top_file"]["operation"])

    def test_large_result_is_explicitly_truncated_not_claimed_complete(self):
        provider = Provider(
            facts=[{"function_name": "f%d" % index, "total_time": 0.1} for index in range(4)],
            coverage={"complete": True},
        )
        enriched, audit = enrich_trace_facts([candidate()], provider, max_result_rows=2)
        self.assertEqual({"available": 1}, audit["status_counts"])
        provenance = enriched[0].context_summary["trace_fact_provenance"]["function_aggregate"]
        self.assertTrue(provenance["coverage"]["truncated"])
        self.assertFalse(provenance["coverage"]["complete"])

    def test_target_and_baseline_are_queried_in_one_round_and_kept_separate(self):
        class SideProvider(Provider):
            def query_batch(self, queries):
                self.calls.append(list(queries))
                return [TraceQueryResult(
                    query.query_id, "available",
                    [{"function_name": "requestLayout" if query.side == "target" else "onMeasure",
                      "total_time": 4.0 if query.side == "target" else 1.0, "count": 2}],
                    coverage={"complete": True},
                ) for query in queries]
        provider = SideProvider()
        enriched, audit = enrich_trace_facts(
            [candidate()], provider,
            baseline_by_frame={"trace::UI_Measure": {
                "frame_key": {"trace_path_id": "base", "function_name": "UI_Measure"},
                "context": {},
            }},
        )
        self.assertEqual(1, len(provider.calls))
        self.assertEqual({"target", "baseline"}, {query.side for query in provider.calls[0]})
        self.assertEqual(2, audit["query_count"])
        self.assertEqual(
            "onMeasure",
            enriched[0].context_summary["comparison_baseline_context"]["frame_func_info"][0]["function_name"],
        )

    def test_provider_error_isolated_to_current_query(self):
        class Broken(Provider):
            def query_batch(self, queries):
                raise RuntimeError("extractor unavailable")
        enriched, audit = enrich_trace_facts([candidate()], Broken())
        self.assertEqual({"error": 1}, audit["status_counts"])
        self.assertEqual("phase_high_load", enriched[0].category)

    def test_report_uses_same_enriched_fact_overlay(self):
        rows = [{
            "trace_path_id": "trace", "function_name": "UI_Measure",
            "matched_trace_path_id": "base", "matched_function_name": "UI_Measure",
            "app_name": "Demo", "test_scene_name": "Launch", "atom_scene_operation": "open",
            "function_cost": 24.0, "matched_function_cost": 12.0,
            "matched_status": "基线未丢帧", "codrax_cause_1": "UI_Measure阶段高负载",
            "root_cause_id_1": "ROOT-MEASURE", "perfsage_category_1": "phase_high_load",
            "evidence_1": "UI_Measure耗时7ms（影响时差7ms）",
            "codrax_impact_ms_1": 7.0, "cause_source_1": "rule_confirmed",
        }]
        fact = {"function_name": "android.view.View.requestLayout", "total_time": 4.5, "count": 4}
        portfolio = {"solutions": [], "metadata": {"trace_fact_overlays": {
            "trace::UI_Measure||ROOT-MEASURE": {"frame_func_info": [fact]}
        }}}
        report = build_report_data(rows, portfolio=portfolio)
        shown = report["frame"]["items"][0]["key_evidence"][0]["functions"]
        self.assertEqual([fact], shown)

    def test_workflow_reselects_expert_action_and_exports_overlay(self):
        provider = Provider(facts=[
            {"function_name": "android.view.View.requestLayout", "total_time": 4.5,
             "running_time": 3.8, "count": 4}
        ], coverage={"complete": True})
        row = {
            "trace_path_id": "trace", "function_name": "UI_Measure",
            "app_name": "Demo", "test_scene_name": "Launch", "atom_scene_operation": "open",
            "function_cost": 24.0, "matched_status": "未匹配",
            "codrax_cause_1": "UI_Measure阶段高负载",
            "root_cause_id_1": "ROOT-MEASURE", "perfsage_category_1": "phase_high_load",
            "evidence_1": "UI_Measure耗时7ms（影响时差7ms）",
            "codrax_impact_ms_1": 7.0, "cause_source_1": "rule_confirmed",
            "cause_phase_name_1": "UI_Measure",
        }
        result = SolutionMiningWorkflow(
            MockModelClient(), Settings(enable_model_refinement=False),
            trace_context_provider=provider,
        ).run([row], jank_threshold_ms=16.67)
        self.assertEqual(
            "phase-measure-known-repeat",
            result["solutions"][0]["mechanism_basis"]["intervention_id"],
        )
        self.assertEqual(1, result["metadata"]["trace_fact_feedback"]["query_count"])
        overlay = result["metadata"]["trace_fact_overlays"]["trace::UI_Measure||ROOT-MEASURE"]
        self.assertEqual("android.view.View.requestLayout", overlay["frame_function_names"][0])


if __name__ == "__main__":
    unittest.main()
