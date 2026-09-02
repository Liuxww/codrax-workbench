import json
import unittest
import shutil
import tempfile
from pathlib import Path

from perfsage.config import Settings
from perfsage.model import MockModelClient
from perfsage.model import ModelClient
from perfsage.solution_mining import SolutionMiningWorkflow
from perfsage.solution_mining import SolutionMiningError


def frame(frame_id, app, impact=10.0, source="codrax_validated"):
    return {
        "trace_path_id": "trace-" + app,
        "function_name": frame_id,
        "matched_trace_path_id": "base-" + app,
        "matched_function_name": "base-" + frame_id,
        "app_name": app,
        "test_scene_name": "滑动",
        "atom_scene_operation": "列表滑动",
        "function_cost": 20.0,
        "matched_function_cost": 12.0,
        "matched_status": "基线未丢帧",
        "codrax_cause_1": "RenderThread线程IO阻塞",
        "codrax_category_1": "io_blocking",
        "evidence_1": "RenderThread频繁IO打断（影响时差10ms）",
        "codrax_impact_ms_1": impact,
        "cause_source_1": source,
    }


class SolutionMiningTest(unittest.TestCase):
    def test_builds_ranked_solution_and_program_owned_estimate(self):
        result = SolutionMiningWorkflow(MockModelClient(), Settings()).run(
            [frame("1", "app-a"), frame("2", "app-b")],
            jank_threshold_ms=16.67,
        )
        self.assertEqual("READY_FOR_REVIEW", result["status"])
        solution = result["solutions"][0]
        self.assertEqual("overview", solution["scope"]["level"])
        self.assertEqual({"low": 5.0, "high": 13.0}, solution["estimated_result"]["optimizable_ms"])
        self.assertEqual({"low": 0, "high": 2}, solution["estimated_result"]["fully_solved_frames"])
        self.assertEqual(2, len(solution["evidence_summary"]["affected_frame_keys"]))
        self.assertEqual(2, len(solution["estimated_result"]["per_frame_optimizable_ms"]))
        self.assertEqual(1, solution["rank"])
        self.assertEqual(1, result["metadata"]["model_attempts"])
        self.assertEqual(0, result["metadata"]["validation_rejections"])

    def test_only_oss_fallback_returns_need_more_evidence(self):
        result = SolutionMiningWorkflow(MockModelClient(), Settings()).run(
            [frame("1", "app-a", source="oss_fallback")],
            jank_threshold_ms=16.67,
        )
        self.assertEqual("NEED_MORE_EVIDENCE", result["status"])
        self.assertEqual([], result["solutions"])

    def test_unknown_internal_category_uses_conservative_fallback(self):
        value = frame("1", "app-a")
        value["codrax_category_1"] = "internal_custom_stall"
        result = SolutionMiningWorkflow(MockModelClient(), Settings()).run(
            [value], jank_threshold_ms=16.67
        )
        self.assertEqual("READY_FOR_REVIEW", result["status"])
        self.assertEqual(
            "generic_fallback",
            result["metadata"]["category_resolution"][0]["resolution"],
        )
        self.assertEqual(
            {"low": 0.1, "high": 0.3},
            {
                "low": result["solutions"][0]["recovery_ratio"]["low"],
                "high": result["solutions"][0]["recovery_ratio"]["high"],
            },
        )
        self.assertTrue(any("internal_custom_stall" in item for item in result["warnings"]))

    def test_internal_category_alias_uses_matching_pattern(self):
        value = frame("1", "app-a")
        value["codrax_category_1"] = "内部IO等待"
        settings = Settings(category_aliases={"内部IO等待": "io_blocking"})
        result = SolutionMiningWorkflow(MockModelClient(), settings).run(
            [value], jank_threshold_ms=16.67
        )
        self.assertEqual("READY_FOR_REVIEW", result["status"])
        resolution = result["metadata"]["category_resolution"][0]
        self.assertEqual("io_blocking", resolution["canonical_category"])
        self.assertEqual("alias", resolution["resolution"])
        self.assertEqual(0.25, result["solutions"][0]["recovery_ratio"]["low"])

    def test_binder_without_minimum_context_is_deferred_not_rejected(self):
        value = frame("1", "app-a")
        value["codrax_category_1"] = "synchronous_binder"
        result = SolutionMiningWorkflow(MockModelClient(), Settings()).run(
            [value], jank_threshold_ms=16.67
        )
        self.assertEqual("NEED_MORE_EVIDENCE", result["status"])
        self.assertEqual([], result["solutions"])
        self.assertEqual(1, len(result["deferred_aggregate_ids"]))

    def test_io_context_and_file_semantics_reach_bounded_model_payload(self):
        class RecordingMock(MockModelClient):
            def generate_json(self, messages):
                self.payload = json.loads(messages[-1]["content"])
                return super().generate_json(messages)

        value = frame("1", "app-a")
        value["io_files_json_1"] = '[{"path":"/data/system/users/0/settings_system.xml","count":9},{"path":"/data/x.log","count":2}]'
        model = RecordingMock()
        result = SolutionMiningWorkflow(model, Settings()).run(
            [value], jank_threshold_ms=16.67
        )
        self.assertEqual("READY_FOR_REVIEW", result["status"])
        context = model.payload["candidate_causes"][0]["context_summary"]
        self.assertEqual(
            "/data/system/users/0/settings_system.xml",
            context["io_top_file"]["path"],
        )
        self.assertEqual(
            "system_settings_persistent_state",
            context["io_top_file"]["semantic_resolution"]["semantic_type"],
        )
        self.assertNotIn("io_files", context)

    def test_external_endpoint_rejects_unmarked_data_before_model_call(self):
        class ExternalStubModel(ModelClient):
            def generate_json(self, messages):
                raise AssertionError("external model must not be called")

        settings = Settings(
            model_endpoint="https://api.deepseek.com/chat/completions",
            model_name="deepseek-v4-pro",
        )
        with self.assertRaises(SolutionMiningError):
            SolutionMiningWorkflow(ExternalStubModel(), settings).run(
                [frame("1", "secret-app")],
                jank_threshold_ms=16.67,
            )

    @unittest.skipUnless(shutil.which("rg"), "ripgrep is required")
    def test_code_root_is_searched_and_model_cites_source(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "frameworks" / "base" / "RenderNode.java"
            source.parent.mkdir(parents=True)
            source.write_text(
                "class RenderNode { void prepareTree() { readState(); } }\n",
                encoding="utf-8",
            )
            value = frame("1", "app-a")
            value["evidence_1"] = (
                "android.view.RenderNode.prepareTree发生同步IO（影响时差10ms）"
            )
            result = SolutionMiningWorkflow(MockModelClient(), Settings()).run(
                [value],
                jank_threshold_ms=16.67,
                code_roots=[Path(temp_dir)],
            )
            self.assertEqual(1, result["metadata"]["code_context"]["source_hit_count"])
            self.assertTrue(result["solutions"][0]["source_refs"])


if __name__ == "__main__":
    unittest.main()
