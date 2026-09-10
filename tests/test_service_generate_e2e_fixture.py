import unittest

from perfsage.frame_data import FrameDataAdapter
from perfsage.cross_scope_contract import validate_cross_scope_input
from perfsage.operation_pattern_mining import OperationPatternMiner
from perfsage.config import Settings
from perfsage.model import MockModelClient
from perfsage.solution_mining import SolutionMiningWorkflow
from examples.service_generate_e2e_fixture import CASES, build_service_generate_inputs, run_generate


class ServiceGenerateFixtureTest(unittest.TestCase):
    def test_constructs_raw_frame_and_operation_inputs_not_results(self):
        data = build_service_generate_inputs()
        self.assertNotIn("cross_scope_context", data)
        self.assertTrue(all(
            (row.get("perfsage_context") or {}).get("root_causes")
            for row in data["operation_context"]["target"]["jank_frames"]
        ))
        # 41 original cases plus 8 raw jank samples shared with operation data.
        self.assertEqual(49, len(data["frame_df"]))
        raw_keys = {(r['trace_path_id'], r['function_name']) for r in data['operation_context']['target']['frames']}
        linked = [r for r in data['frame_df'] if (r['perfsage_context']['frame_key']['trace_path_id'], r['perfsage_context']['frame_key']['function_name']) in raw_keys]
        self.assertEqual(8, len(linked))
        analysis = FrameDataAdapter().build(data["frame_df"])
        self.assertEqual(len(data["frame_df"]), analysis.frame_count)
        self.assertEqual({item[0] for item in CASES}, {cause.category for frame in analysis.frames for cause in frame.causes})
        statuses = {frame.matched_status for frame in analysis.frames}
        self.assertIn("基线未丢帧", statuses)
        self.assertIn("基线丢帧", statuses)
        self.assertEqual(12, sum(frame.matched_status == "基线丢帧" for frame in analysis.frames))
        result = OperationPatternMiner().analyze(data["operation_context"])
        self.assertIn("repeated_regression", {item["pattern_type"] for item in result["canonical_insights"]})
        validate_cross_scope_input(data["operation_context"])

    def test_fixture_uses_internal_root_cause_text_conventions(self):
        rows = build_service_generate_inputs()["frame_df"]
        names = {}
        for row in rows:
            cause = row["perfsage_context"]["root_causes"][0]
            names.setdefault(cause["perfsage_category"], set()).add(cause["cause"])

        for category in (
            "priority_inversion", "shader_compilation", "jit_compilation",
            "io_blocking", "synchronous_binder",
        ):
            self.assertTrue(all("线程" in name for name in names[category]))
        self.assertEqual({"Measure阶段高负载"}, names["phase_high_load"])
        self.assertEqual({"demo_lock锁竞争"}, names["lock_contention"])
        self.assertTrue(any("UI_doFrame函数被阻塞" in name for name in names["sleep_blocking"]))

    def test_calls_real_service_generate_contract(self):
        captured = {}

        class RecordingService:
            def generate(self, frame_df, app_summary_df, *, operation_context, perfsage_enabled):
                captured.update({"frame_count": len(frame_df), "app_count": len(app_summary_df),
                                 "schema": operation_context["schema_version"], "enabled": perfsage_enabled})
                return "report.html"

        self.assertEqual("report.html", run_generate(RecordingService()))
        self.assertGreater(captured["frame_count"], len(CASES))
        self.assertEqual("operation_context/0.1", captured["schema"])
        self.assertTrue(captured["enabled"])

    def test_demo_report_derives_top_three_atom_operations_per_root_cause(self):
        from examples.demo_frame_report_service import _report_data

        analysis = FrameDataAdapter().build(build_service_generate_inputs()["frame_df"])
        issues = _report_data(analysis)["overview"]["core_issues"]
        self.assertTrue(issues)
        self.assertTrue(all(1 <= len(issue["main_atom_operations"]) <= 3 for issue in issues))
        for issue in issues:
            counts = [item["affected_frames"] for item in issue["main_atom_operations"]]
            self.assertEqual(counts, sorted(counts, reverse=True))

    def test_root_cause_recommendations_are_evidence_selected_not_all_categories(self):
        data = build_service_generate_inputs()
        portfolio = SolutionMiningWorkflow(
            MockModelClient(), Settings(enable_model_refinement=False)
        ).run(data["frame_df"], jank_threshold_ms=16.6667)
        selection = portfolio["metadata"]["report_recommendation_selection"]
        promoted = [
            item for item in portfolio["solutions"]
            if (item.get("scope") or {}).get("level") == "overview"
        ]
        selected = [item for item in promoted if (item.get("report_selection") or {}).get("selected")]

        self.assertLessEqual(selection["selected_count"], 5)
        self.assertEqual(selection["selected_count"], len(selected))
        self.assertGreater(selection["candidate_count"], selection["selected_count"])
        self.assertTrue(all(item.get("evidence_identity") for item in promoted))
        self.assertTrue(any(
            (item.get("report_selection") or {}).get("reason") != "selected"
            for item in promoted
        ))
        io_identities = {
            (item.get("evidence_identity") or {}).get("io_path")
            for item in portfolio["solutions"]
            if item.get("accounting_category") == "io_blocking"
        }
        shader_identities = {
            (item.get("evidence_identity") or {}).get("function")
            for item in portfolio["solutions"]
            if item.get("accounting_category") == "shader_compilation"
        }
        self.assertEqual({
            "/data/user/0/demo/shared_prefs/config.xml",
            "/data/user/0/demo/databases/metrics.db",
        }, io_identities)
        self.assertEqual({"shaderc_compile_into_spv", "preparePipelines"}, shader_identities)
        visible_titles = [item["title"] for item in selected]
        self.assertTrue(all(not title.endswith("优化建议") for title in visible_titles))
        self.assertTrue(any("shaderc_compile_into_spv" in title for title in visible_titles))
        self.assertTrue(any("result-worker" in title for title in visible_titles))

    def test_fixture_separates_application_and_system_source_responsibility(self):
        data = build_service_generate_inputs()
        portfolio = SolutionMiningWorkflow(
            MockModelClient(), Settings(enable_model_refinement=False)
        ).run(data["frame_df"], jank_threshold_ms=16.6667)
        application_phase = [
            item for item in portfolio["solutions"]
            if item.get("accounting_category") == "phase_high_load"
            and (item.get("code_ownership") or {}).get("owner") == "application_or_product"
        ]
        system_source = [
            item for item in portfolio["solutions"]
            if (item.get("code_ownership") or {}).get("owner") == "android_system"
        ]
        self.assertTrue(application_phase)
        self.assertTrue(all(not item.get("code_changes") for item in application_phase))
        self.assertGreaterEqual(len(system_source), 2)
        self.assertTrue(all(item.get("code_changes") for item in system_source))
        self.assertEqual(
            {"ViewRootImpl.java", "SurfaceFlinger.cpp"},
            {
                item["code_changes"][0]["location"]["relative_path"].split("/")[-1]
                for item in system_source
            },
        )

    def test_batched_model_cannot_bypass_root_cause_report_limit(self):
        data = build_service_generate_inputs()
        portfolio = SolutionMiningWorkflow(
            MockModelClient(), Settings(model_batch_size=2, max_model_retries=0)
        ).run(data["frame_df"], jank_threshold_ms=16.6667)
        selected = [
            item for item in portfolio["solutions"]
            if (item.get("report_selection") or {}).get("selected")
        ]
        summary = portfolio["metadata"]["report_recommendation_selection"]
        self.assertEqual(summary["selected_count"], len(selected))
        self.assertLessEqual(len(selected), summary["limit"])

    def test_fixture_has_a_real_retrievable_code_anchor(self):
        from examples.demo_frame_report_service import DEMO_CODE_ROOT
        from perfsage.code_workspace import LocalCodeWorkspace

        analysis = FrameDataAdapter().build(build_service_generate_inputs()["frame_df"])
        io_candidate = next(item for item in analysis.cause_aggregates if item.category == "io_blocking")
        context = LocalCodeWorkspace([DEMO_CODE_ROOT]).build_context([io_candidate])
        sources = context["by_cause_ref"][0]["sources"]
        self.assertTrue(sources)
        self.assertTrue(any("blocking_io" in str(item.get("performance_signals")) for item in sources))

    def test_fixture_has_a_retrievable_gpu_submission_anchor(self):
        from examples.demo_frame_report_service import DEMO_CODE_ROOT
        from perfsage.code_workspace import LocalCodeWorkspace

        analysis = FrameDataAdapter().build(build_service_generate_inputs()["frame_df"])
        gpu_candidate = next(item for item in analysis.cause_aggregates if item.category == "gpu_long_task")
        context = LocalCodeWorkspace([DEMO_CODE_ROOT]).build_context([gpu_candidate])
        sources = context["by_cause_ref"][0]["sources"]
        self.assertTrue(sources)
        self.assertTrue(any("bufferqueue_boundary" in str(item.get("performance_signals")) for item in sources))


if __name__ == "__main__":
    unittest.main()
