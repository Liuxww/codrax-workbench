import json
import unittest
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

from perfsage.config import Settings
from perfsage.code_index import IndexBuildStats, usable_ripgrep
from perfsage.diagnostics import PipelineDiagnostics
from perfsage.model import MockModelClient, ModelError
from perfsage.model import ModelClient
from perfsage.report_integration import attach_solution_portfolio
from perfsage.solution_mining import SolutionMiningWorkflow
from perfsage.solution_mining import SolutionMiningError
from perfsage.solution_mining import (
    _is_internal_analysis_process_action,
    _is_research_inspiration_problem,
    _limit_research_repetition,
    _prepare_code_index,
    _source_matches_runtime_anchor,
    _source_supports_code_change,
)


def frame(function_name, app, impact=10.0, source="codrax_validated"):
    return {
        "trace_path_id": "trace-" + app,
        "function_name": function_name,
        "matched_trace_path_id": "base-" + app,
        "matched_function_name": "base-" + function_name,
        "app_name": app,
        "test_scene_name": "滑动",
        "atom_scene_operation": "列表滑动",
        "function_cost": 20.0,
        "matched_function_cost": 12.0,
        "matched_status": "基线未丢帧",
        "codrax_cause_1": "RenderThread线程IO阻塞",
        "root_cause_id_1": "ROOT-IO",
        "perfsage_category_1": "io_blocking",
        "evidence_1": "RenderThread频繁IO打断（影响时差10ms）",
        "codrax_impact_ms_1": impact,
        "cause_source_1": source,
    }


class SolutionMiningTest(unittest.TestCase):
    def test_dequeue_buffer_text_uses_reviewed_render_phase_branch_when_category_is_unmapped(self):
        value = frame("dequeue-frame", "app-a")
        value.update({
            "codrax_cause_1": "dequeueBuffer耗时",
            "root_cause_id_1": "ROOT-DEQUEUE",
            "perfsage_category_1": "temporarily_unmapped_phase",
            "evidence_1": "RenderThread在dequeueBuffer等待可写缓冲12.4ms（影响时差10ms）",
            "cause_context_1": {
                "phase_name": "dequeueBuffer",
                "phase_names": ["dequeueBuffer"],
            },
        })
        with patch("perfsage.solution_mining._bundled_aosp_source_root", return_value=None):
            result = SolutionMiningWorkflow(
                MockModelClient(), Settings(enable_model_refinement=False)
            ).run([value], jank_threshold_ms=16.67)

        solution = result["solutions"][0]
        visible = " ".join(str(action.get("change") or "") for action in solution["actions"])
        self.assertEqual("verify", solution["recommendation_mode"])
        self.assertTrue(any(token in visible for token in ("BufferQueue", "可写缓冲", "Surface", "Fence")))
        self.assertNotIn("区分同步IO、锁等待、同步Binder", visible)

    def test_unmapped_generic_cause_is_not_presented_as_modifiable(self):
        value = frame("unknown-frame", "app-a")
        value.update({
            "codrax_cause_1": "当前版本出现未知等待",
            "root_cause_id_1": "ROOT-UNKNOWN",
            "perfsage_category_1": "temporarily_unmapped_category",
            "evidence_1": "仅确认该帧存在8ms未知等待（影响时差8ms）",
        })
        with patch("perfsage.solution_mining._bundled_aosp_source_root", return_value=None):
            result = SolutionMiningWorkflow(
                MockModelClient(), Settings(enable_model_refinement=False)
            ).run([value], jank_threshold_ms=16.67)

        solution = result["solutions"][0]
        self.assertEqual("insufficient", solution["recommendation_mode"])
        self.assertEqual("insufficient_evidence", solution["recommendation_status"])
        self.assertEqual("diagnostic", solution["recommendation_level"])
        self.assertEqual(0.0, solution["recovery_ratio"]["high"])

    def test_compact_model_draft_is_materialized_and_process_steps_are_dropped(self):
        class CompactDraftModel(ModelClient):
            def generate_json(self, messages):
                payload = json.loads(messages[-1]["content"])
                drafts = []
                for candidate in payload["candidate_causes"]:
                    expert = candidate.get("expert_decision") or {}
                    actions = expert.get("actions") or ["将同步IO移出帧关键路径"]
                    drafts.append({
                        "frame_key": candidate["frame_key"],
                        "root_cause_id": candidate["root_cause_id"],
                        "title": "当前帧IO处理建议",
                        "actions": [
                            {"change": actions[0], "implementation_hint": "按当前文件读写语义实施并处理缓存失效。"},
                            {"change": "继续检索源码并补齐调用链", "implementation_hint": "定位真实入口"},
                        ],
                        "conditional_alternatives": [],
                    })
                return {"schema_version": 1, "status": "READY_FOR_REVIEW", "summary": "ok", "solutions": drafts}

        with patch("perfsage.solution_mining._bundled_aosp_source_root", return_value=None):
            result = SolutionMiningWorkflow(
                CompactDraftModel(), Settings(model_batch_size=1, max_model_retries=0)
            ).run([frame("compact", "app-a")], jank_threshold_ms=16.67)

        self.assertEqual(1, result["metadata"]["model_refined_frame_count"])
        self.assertEqual("model_draft", result["solutions"][0]["generation_source"])
        visible = " ".join(
            str(action.get("change") or "") for action in result["solutions"][0]["actions"]
        )
        self.assertNotIn("检索源码", visible)

    def test_model_batches_run_concurrently_and_merge_in_input_order(self):
        class ConcurrentMock(MockModelClient):
            def __init__(self):
                self.active = 0
                self.max_active = 0
                self.lock = threading.Lock()

            @property
            def parallelism(self):
                return 4

            def generate_json(self, messages):
                with self.lock:
                    self.active += 1
                    self.max_active = max(self.max_active, self.active)
                try:
                    time.sleep(0.05)
                    return super().generate_json(messages)
                finally:
                    with self.lock:
                        self.active -= 1

        values = [frame(str(index), "app-%d" % index) for index in range(4)]
        model = ConcurrentMock()
        with patch("perfsage.solution_mining._bundled_aosp_source_root", return_value=None):
            result = SolutionMiningWorkflow(
                model,
                Settings(model_batch_size=1, max_model_retries=0),
            ).run(values, jank_threshold_ms=16.67)

        self.assertGreaterEqual(model.max_active, 2)
        self.assertEqual(4, result["metadata"]["model_refined_frame_count"])
        self.assertEqual(4, result["metadata"]["model_concurrency"])
        self.assertEqual(4, result["metadata"]["model_attempts"])

    def test_configured_code_index_is_built_once_with_visible_progress(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "source"
            root.mkdir()
            index_path = Path(temp_dir) / "cache" / "code.sqlite"

            class FakeIndex:
                exists = False
                path = index_path

                def __init__(self, path):
                    self.path = Path(path)

                def build(self, roots, progress, max_workers=8):
                    progress("rg check passed: ripgrep test")
                    progress("processed 1000/2000 files for root 1/1; changed=1000 unchanged=0")
                    return IndexBuildStats(1, 2000, 2000, 0, 0, 80, 1.25)

            diagnostics = PipelineDiagnostics()
            with patch("perfsage.solution_mining.CodeIndex", FakeIndex):
                result = _prepare_code_index(index_path, [root], diagnostics)

            self.assertEqual(index_path, result)
            self.assertTrue(any(
                event["stage"] == "code_index_build"
                and event["status"] == "running"
                and event.get("progress", "").startswith("rg check passed")
                for event in diagnostics.events
            ))
            self.assertEqual("completed", diagnostics.events[-1]["status"])
            self.assertEqual(2000, diagnostics.events[-1]["indexed_files"])

    def test_matching_persistent_code_index_is_reused_without_build(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = (Path(temp_dir) / "source").resolve()
            root.mkdir()
            index_path = Path(temp_dir) / "cache" / "code.sqlite"

            class FakeIndex:
                exists = True

                def __init__(self, path):
                    self.path = Path(path)

                def indexed_roots(self):
                    return (root,)

                def describe(self):
                    return {"root_count": 1, "file_count": 2000, "symbol_count": 80}

                def build(self, roots, progress):
                    raise AssertionError("cache hit must not rebuild the index")

            diagnostics = PipelineDiagnostics()
            with patch("perfsage.solution_mining.CodeIndex", FakeIndex):
                result = _prepare_code_index(index_path, [root], diagnostics)

            self.assertEqual(index_path, result)
            self.assertEqual("code_index_cache", diagnostics.events[-1]["stage"])
            self.assertEqual("hit", diagnostics.events[-1]["status"])
            self.assertEqual(2000, diagnostics.events[-1]["file_count"])

    def test_research_is_reserved_for_system_problem_without_code_fix(self):
        expert = {"aosp_source_evidence": [{"id": "scheduler"}], "recommendation_match_score": 80}
        system = {"owner": "android_system"}
        self.assertTrue(_is_research_inspiration_problem({"code_changes": []}, expert, system))
        self.assertFalse(_is_research_inspiration_problem({"code_changes": [{"source_id": "src"}]}, expert, system))
        self.assertFalse(_is_research_inspiration_problem({"code_changes": []}, expert, {"owner": "application_or_product"}))

    def test_same_paper_is_kept_only_on_highest_impact_solution(self):
        paper = {"research_id": "paper-1", "title": "Specific hard problem"}
        solutions = [
            {"evidence_summary": {"affected_frames": 9}, "research_inspirations": [dict(paper)]},
            {"evidence_summary": {"affected_frames": 3}, "research_inspirations": [dict(paper)]},
        ]
        _limit_research_repetition(solutions, max_uses_per_paper=1)
        self.assertEqual(1, len(solutions[0]["research_inspirations"]))
        self.assertEqual([], solutions[1]["research_inspirations"])

    def test_builds_ranked_solution_and_program_owned_estimate(self):
        first, second = frame("1", "app-a"), frame("2", "app-b")
        for value in (first, second):
            value["io_files_json_1"] = json.dumps([
                {"path": "/data/user/0/example/shared_prefs/state.xml", "count": 3}
            ])
        result = SolutionMiningWorkflow(MockModelClient(), Settings()).run(
            [first, second],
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
        self.assertNotIn("mechanism", solution)
        self.assertNotIn("expert_decision", solution)
        self.assertEqual(1, result["metadata"]["model_attempts"])
        self.assertEqual(0, result["metadata"]["validation_rejections"])
        self.assertIn("程序已将相同建议跨帧归并", result["summary"])
        self.assertIn("model_stage_summary", result["metadata"])
        self.assertGreater(result["solutions"][0]["evidence_match"]["score"], 0)
        self.assertTrue(result["solutions"][0]["evidence_match"]["factors"])
        # The selected Android mechanism card must survive the complete
        # candidate -> model -> output decoration path.  The input only proves
        # that files exist, not whether it is a read or write, so it must stay
        # an explicit inspection card instead of inventing a cache change.
        self.assertEqual(
            "io-read-write-semantics-unknown",
            result["solutions"][0]["mechanism_basis"]["intervention_id"],
        )
        self.assertEqual("inspect", result["solutions"][0]["mechanism_basis"]["mode"])
        # A routine application IO fix should prefer its actionable engineering
        # recommendation instead of decorating it with a broad research paper.
        self.assertEqual([], result["solutions"][0]["research_inspirations"])
        self.assertEqual(0, result["metadata"]["research_inspiration_solution_count"])
        self.assertEqual([], result["metadata"]["research_inspiration_ids"])

    def test_per_frame_gain_never_exceeds_frame_duration_or_inverts(self):
        value = frame("oversized-impact", "app-a", impact=100.0)
        value["io_files_json_1"] = json.dumps([
            {"path": "/data/user/0/example/shared_prefs/state.xml", "count": 3}
        ])
        result = SolutionMiningWorkflow(MockModelClient(), Settings()).run(
            [value], jank_threshold_ms=16.67,
        )
        gain = next(iter(result["solutions"][0]["estimated_result"]["per_frame_optimizable_ms"].values()))
        self.assertLessEqual(gain["low"], gain["high"])
        self.assertLessEqual(gain["high"], value["function_cost"])

    def test_same_category_with_different_evidence_objects_is_not_merged(self):
        first = frame("1", "app-a")
        second = frame("2", "app-b")
        first["io_files_json_1"] = json.dumps([
            {"path": "/data/user/0/example/shared_prefs/state.xml", "count": 3}
        ])
        second["root_cause_id_1"] = "ROOT-IO-B"
        second["io_files_json_1"] = json.dumps([
            {"path": "/data/user/0/example/databases/timeline.db", "count": 2}
        ])

        result = SolutionMiningWorkflow(MockModelClient(), Settings()).run(
            [first, second], jank_threshold_ms=16.67
        )

        self.assertEqual(2, len(result["solutions"]))
        self.assertNotEqual(
            result["solutions"][0]["solution_fingerprint"],
            result["solutions"][1]["solution_fingerprint"],
        )
        self.assertEqual(
            {
                "/data/user/0/example/shared_prefs/state.xml",
                "/data/user/0/example/databases/timeline.db",
            },
            {item["evidence_identity"]["io_path"] for item in result["solutions"]},
        )
        self.assertEqual(0, result["metadata"]["report_recommendation_selection"]["selected_count"])

    def test_model_refinement_is_batched_and_keeps_successful_batches(self):
        class CountingMock(MockModelClient):
            def __init__(self):
                self.calls = 0

            def generate_json(self, messages):
                self.calls += 1
                return super().generate_json(messages)

        model = CountingMock()
        result = SolutionMiningWorkflow(
            model, Settings(model_batch_size=2, max_model_retries=0),
            max_model_refined_frames=5,
        ).run(
            [frame(str(index), "app-%d" % index) for index in range(1, 6)],
            jank_threshold_ms=16.67,
        )
        self.assertEqual(3, model.calls)
        self.assertEqual(5, result["metadata"]["model_refined_frame_count"])
        self.assertEqual(0, result["metadata"]["deterministic_frame_count"])
        self.assertEqual(2, result["metadata"]["model_batch_size"])

    def test_partial_batch_rejection_preserves_diagnostics_and_successful_batches(self):
        class RejectSecondBatch(MockModelClient):
            def __init__(self):
                self.calls = 0

            def generate_json(self, messages):
                self.calls += 1
                result = super().generate_json(messages)
                if self.calls == 2:
                    result["solutions"][0]["actions"][0]["change"] = "减少线程耗时"
                return result

        result = SolutionMiningWorkflow(
            RejectSecondBatch(), Settings(model_batch_size=1, max_model_retries=0),
            max_model_refined_frames=2,
        ).run([frame("1", "app-a"), frame("2", "app-b")], jank_threshold_ms=16.67)
        self.assertEqual(1, result["metadata"]["model_refined_frame_count"])
        self.assertEqual("LLM_PARTIAL_REJECTED", result["metadata"]["model_fallback_reason"])
        self.assertEqual(1, result["metadata"]["model_failed_batch_count"])
        self.assertTrue(result["metadata"]["validation_history"])

    def test_only_oss_fallback_returns_reference_only_without_benefit(self):
        result = SolutionMiningWorkflow(MockModelClient(), Settings()).run(
            [frame("1", "app-a", source="oss_fallback")],
            jank_threshold_ms=16.67,
        )
        self.assertEqual("NEED_MORE_EVIDENCE", result["status"])
        self.assertEqual(1, len(result["solutions"]))
        solution = result["solutions"][0]
        self.assertEqual("reference_only", solution["recommendation_status"])
        self.assertEqual("diagnostic", solution["recommendation_level"])
        self.assertEqual("verify", solution["recommendation_mode"])
        self.assertTrue(solution["actions"][0]["change"].startswith("需核查："))
        self.assertEqual({}, solution["estimated_result"]["optimizable_ms"])
        self.assertEqual("frame", solution["scope"]["level"])

    def test_disabled_model_keeps_full_deterministic_coverage(self):
        result = SolutionMiningWorkflow(
            MockModelClient(), Settings(enable_model_refinement=False)
        ).run([frame("1", "app-a")], jank_threshold_ms=16.67)
        self.assertEqual("disabled", result["metadata"]["model_skipped"])
        solution = result["solutions"][0]
        self.assertEqual("deterministic_pattern", solution["generation_source"])
        self.assertEqual([], solution["code_changes"])
        self.assertEqual("application_or_product", solution["code_ownership"]["owner"])
        events = result["metadata"]["pipeline_diagnostics"]
        self.assertIn(
            ("llm_call", "skipped", "MODEL_REFINEMENT_DISABLED"),
            {(item["stage"], item["status"], item.get("reason_code")) for item in events},
        )
        self.assertEqual("completed", result["metadata"]["pipeline_status"])

    def test_aosp_reference_is_not_a_system_edit_for_application_phase_load(self):
        value = frame("phase-app", "app-a")
        value.update({
            "root_cause_id_1": "ROOT-PHASE-APP",
            "perfsage_category_1": "phase_high_load",
            "codrax_cause_1": "Measure阶段高负载",
            "cause_context_json_1": json.dumps({
                "phase_name": "Measure",
                "frame_func_info": [{
                    "function_name": "UI_Measure", "running_time": 8.0, "total_time": 12.0,
                }],
            }),
        })
        result = SolutionMiningWorkflow(
            MockModelClient(), Settings(enable_model_refinement=False)
        ).run([value], jank_threshold_ms=16.67)
        solution = result["solutions"][0]
        self.assertEqual("application_or_product", solution["code_ownership"]["owner"])
        self.assertEqual("Application / product UI", solution["target"]["layer"])
        self.assertEqual([], solution["code_changes"])
        self.assertTrue(solution["reference_materials"])

    def test_framework_render_entry_does_not_prove_aosp_edit_ownership(self):
        value = frame("phase-framework", "app-a")
        value.update({
            "root_cause_id_1": "ROOT-PHASE-FRAMEWORK",
            "perfsage_category_1": "phase_high_load",
            "codrax_cause_1": "ViewRootImpl.performMeasure阶段高负载",
            "cause_context_json_1": json.dumps({
                "phase_name": "Measure",
                "frame_func_info": [{
                    "function_name": "android.view.ViewRootImpl.performMeasure",
                    "running_time": 8.0, "total_time": 12.0,
                }],
            }),
        })
        result = SolutionMiningWorkflow(
            MockModelClient(), Settings(enable_model_refinement=False)
        ).run([value], jank_threshold_ms=16.67)
        solution = result["solutions"][0]
        self.assertEqual("unknown", solution["code_ownership"]["owner"])
        self.assertEqual([], solution["code_changes"])

    def test_internal_source_miss_falls_back_to_aosp_per_cause(self):
        value = frame("phase-framework-fallback", "app-a")
        value.update({
            "root_cause_id_1": "ROOT-PHASE-FALLBACK",
            "perfsage_category_1": "phase_high_load",
            "codrax_cause_1": "ViewRootImpl.performMeasure阶段高负载",
            "cause_context_json_1": json.dumps({
                "phase_name": "Measure",
                "frame_func_info": [{
                    "function_name": "android.view.ViewRootImpl.performMeasure",
                    "running_time": 8.0,
                    "total_time": 12.0,
                }],
            }),
        })
        with tempfile.TemporaryDirectory() as temp_dir:
            result = SolutionMiningWorkflow(
                MockModelClient(), Settings(enable_model_refinement=False)
            ).run([value], jank_threshold_ms=16.67, code_roots=[Path(temp_dir)])

        self.assertEqual(
            "provided_internal_source_with_aosp_fallback",
            result["metadata"]["code_source_kind"],
        )
        solution = result["solutions"][0]
        self.assertEqual([], solution["code_changes"])

    def test_missing_supply_facts_are_diagnostics_not_optimization_advice(self):
        value = frame("1", "app-a")
        value["perfsage_category_1"] = "compute_supply_shortage"
        value["codrax_cause_1"] = "RenderThread供给不足"
        result = SolutionMiningWorkflow(
            MockModelClient(), Settings(enable_model_refinement=False)
        ).run([value], jank_threshold_ms=16.67)
        self.assertEqual([], result["solutions"])
        self.assertEqual("NEED_MORE_EVIDENCE", result["status"])
        skipped = [
            item for item in result["metadata"]["pipeline_diagnostics"]
            if item["stage"] == "recommendation_eligibility"
        ]
        self.assertEqual(1, len(skipped))
        self.assertEqual("MISSING_TARGET_SUPPLY_FACTS", skipped[0]["reason_code"])
        self.assertEqual(["target_supply", "baseline_supply"], skipped[0]["required_fields"])

    def test_pipeline_diagnostics_distinguish_model_acceptance(self):
        result = SolutionMiningWorkflow(MockModelClient(), Settings()).run(
            [frame("1", "app-a")], jank_threshold_ms=16.67
        )
        events = result["metadata"]["pipeline_diagnostics"]
        states = {(item["stage"], item["status"]) for item in events}
        self.assertIn(("input_contract", "passed"), states)
        self.assertIn(("llm_call", "completed"), states)
        self.assertIn(("llm_validation", "passed"), states)
        self.assertIn(("portfolio_build", "completed"), states)

    def test_pipeline_diagnostics_explain_no_formal_candidate(self):
        result = SolutionMiningWorkflow(MockModelClient(), Settings()).run(
            [frame("1", "app-a", source="oss_fallback")],
            jank_threshold_ms=16.67,
        )
        final = result["metadata"]["pipeline_diagnostics"][-1]
        self.assertEqual("workflow_complete", final["stage"])
        self.assertEqual("NO_FORMAL_CANDIDATE", final["reason_code"])

    def test_unknown_internal_category_uses_conservative_fallback(self):
        value = frame("1", "app-a")
        value["perfsage_category_1"] = "internal_custom_stall"
        result = SolutionMiningWorkflow(MockModelClient(), Settings()).run(
            [value], jank_threshold_ms=16.67
        )
        self.assertEqual("READY_FOR_REVIEW", result["status"])
        self.assertEqual(
            {"low": 0.0, "high": 0.0},
            {
                "low": result["solutions"][0]["recovery_ratio"]["low"],
                "high": result["solutions"][0]["recovery_ratio"]["high"],
            },
        )
        self.assertEqual("insufficient", result["solutions"][0]["recommendation_mode"])
        self.assertTrue(any("internal_custom_stall" in item for item in result["warnings"]))
        self.assertEqual([], result["solutions"][0]["code_changes"])

    def test_binder_code_change_requires_binder_related_source(self):
        unrelated = {
            "path": "frameworks/base/core/java/android/view/ViewRootImpl.java",
            "anchor": "performTraversals",
            "content": "void performTraversals() { scheduleTraversals(); }",
            "performance_signals": [],
        }
        binder = {
            "path": "services/core/java/com/android/server/DemoService.java",
            "anchor": "handleRequest",
            "content": "reply.writeInt(remote.transact(code, data, reply, 0));",
            "performance_signals": [{"type": "binder_sync", "matched_token": "transact"}],
        }
        self.assertFalse(_source_supports_code_change("synchronous_binder", unrelated))
        self.assertTrue(_source_supports_code_change("synchronous_binder", binder))
        self.assertFalse(_source_supports_code_change("internal_custom_stall", binder))

    def test_runtime_source_match_requires_class_and_method_identity(self):
        source = {
            "relative_path": "core/java/android/view/ViewRootImpl.java",
            "anchor": "performTraversals",
        }
        self.assertTrue(_source_matches_runtime_anchor(
            source, "android.view.ViewRootImpl.performTraversals"
        ))
        self.assertFalse(_source_matches_runtime_anchor(
            source, "com.example.CustomRoot.performTraversals"
        ))
        self.assertFalse(_source_matches_runtime_anchor(source, "performTraversals"))

    def test_source_retrieval_state_is_not_user_facing_advice(self):
        self.assertTrue(_is_internal_analysis_process_action(
            "Trace点位已定位到该源码符号，但片段未暴露唯一阻塞API"
        ))

    def test_perfsage_category_uses_matching_pattern_directly(self):
        value = frame("1", "app-a")
        value["perfsage_category_1"] = "io_blocking"
        result = SolutionMiningWorkflow(MockModelClient(), Settings()).run(
            [value], jank_threshold_ms=16.67
        )
        self.assertEqual("READY_FOR_REVIEW", result["status"])
        self.assertEqual(["io_blocking"], result["metadata"]["categories"])
        self.assertEqual(0.25, result["solutions"][0]["recovery_ratio"]["low"])

    def test_binder_without_minimum_context_gets_conditional_frame_advice(self):
        value = frame("1", "app-a")
        value["perfsage_category_1"] = "synchronous_binder"
        result = SolutionMiningWorkflow(MockModelClient(), Settings()).run(
            [value], jank_threshold_ms=16.67
        )
        self.assertEqual("READY_FOR_REVIEW", result["status"])
        self.assertEqual(1, len(result["solutions"]))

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
        self.assertEqual(2, len(context["io_files"]))
        self.assertEqual("/data/x.log", context["io_files"][1]["path"])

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

    def test_external_endpoint_rejects_code_without_public_evaluation_markers(self):
        class ExternalStubModel(ModelClient):
            def generate_json(self, messages):
                raise AssertionError("external model must not be called")

        settings = Settings(model_endpoint="https://api.deepseek.com/chat/completions", model_name="deepseek-v4-flash")
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(SolutionMiningError):
                SolutionMiningWorkflow(ExternalStubModel(), settings).run(
                    [frame("1", "secret-app")], jank_threshold_ms=16.67,
                    report_context={"external_validation": True},
                    code_roots=[Path(temp_dir)],
                )

    def test_rejects_device_or_retrace_validation_steps(self):
        class DeviceValidationMock(MockModelClient):
            def generate_json(self, messages):
                result = super().generate_json(messages)
                result["solutions"][0]["validation"] = ["重新抓取Trace并进行真机A/B"]
                return result

        result = SolutionMiningWorkflow(
            DeviceValidationMock(), Settings(max_model_retries=0)
        ).run([frame("1", "app-a")], jank_threshold_ms=16.67)
        self.assertEqual("READY_FOR_REVIEW", result["status"])
        errors = result["metadata"]["validation_history"][0]
        self.assertTrue(any("违反离线验证约束" in item for item in errors))
        self.assertEqual(
            "deterministic_pattern", result["solutions"][0]["generation_source"]
        )

    def test_rejects_guardrail_text_misplaced_in_optimization_actions(self):
        class GuardrailAsActionMock(MockModelClient):
            def generate_json(self, messages):
                result = super().generate_json(messages)
                result["solutions"][0]["actions"][0]["change"] = (
                    "找不到时不得指定虚构Shader文件、Vulkan API或缓存键。"
                )
                return result

        value = frame("1", "app-a")
        value["perfsage_category_1"] = "shader_compilation"
        result = SolutionMiningWorkflow(
            GuardrailAsActionMock(), Settings(max_model_retries=0)
        ).run([value], jank_threshold_ms=16.67)
        errors = result["metadata"]["validation_history"][0]
        self.assertTrue(any("输出了生成约束" in item for item in errors))
        action_text = " ".join(
            action["change"] for action in result["solutions"][0]["actions"]
        )
        self.assertNotIn("不得指定虚构Shader文件", action_text)

    def test_drops_guardrail_leaking_optional_alternatives_without_rejecting_primary_solution(self):
        class GuardrailAlternativeMock(MockModelClient):
            def generate_json(self, messages):
                result = super().generate_json(messages)
                result["solutions"][0]["conditional_alternatives"] = [
                    {"condition": "上下文不足", "recommendation": "不得指定虚构Shader文件。"}
                ]
                return result

        result = SolutionMiningWorkflow(
            GuardrailAlternativeMock(), Settings(max_model_retries=0)
        ).run([frame("1", "app-a")], jank_threshold_ms=16.67)
        self.assertEqual(0, result["metadata"]["validation_rejections"])
        self.assertEqual([], result["solutions"][0]["conditional_alternatives"])
        events = result["metadata"]["pipeline_diagnostics"]
        self.assertTrue(any(event["stage"] == "llm_normalization" for event in events))

    def test_rejects_investigation_steps_misplaced_in_modification_actions(self):
        class InvestigationAsActionMock(MockModelClient):
            def generate_json(self, messages):
                result = super().generate_json(messages)
                result["solutions"][0]["actions"][0]["change"] = (
                    "用现有编译线程名、场景和frame_func_info检索真实Shader或管线创建入口。"
                )
                return result

        value = frame("1", "app-a")
        # IO has enough trace facts for a direct modification branch.  A bare
        # lookup is therefore not an acceptable substitute for a change.
        value["perfsage_category_1"] = "io_blocking"
        result = SolutionMiningWorkflow(
            InvestigationAsActionMock(), Settings(max_model_retries=0)
        ).run([value], jank_threshold_ms=16.67)
        errors = result["metadata"]["validation_history"][0]
        self.assertTrue(any("只是检索、定位或补齐信息" in item for item in errors))
        action_text = " ".join(action["change"] for action in result["solutions"][0]["actions"])
        self.assertIn("缓存", action_text)
        self.assertNotIn("检索真实Shader", action_text)

    def test_accepts_concrete_verification_action_for_evidence_limited_branch(self):
        class ShaderVerificationMock(MockModelClient):
            def generate_json(self, messages):
                result = super().generate_json(messages)
                result["solutions"][0]["actions"][0]["change"] = (
                    "需核查：检查编译入口属于shaderc/GLSL、OpenGL编译或Vulkan Pipeline创建；"
                    "命中后分别进入SPIR-V预置、场景预热或版本键去重分支。"
                )
                return result

        value = frame("1", "app-a")
        value["perfsage_category_1"] = "shader_compilation"
        result = SolutionMiningWorkflow(
            ShaderVerificationMock(), Settings(max_model_retries=0)
        ).run([value], jank_threshold_ms=16.67)
        self.assertEqual(0, result["metadata"]["validation_rejections"])
        self.assertEqual("verify", result["solutions"][0]["recommendation_mode"])

    def test_rejects_internal_source_analysis_even_for_verification_branch(self):
        class InternalAnalysisAsActionMock(MockModelClient):
            def generate_json(self, messages):
                result = super().generate_json(messages)
                result["solutions"][0]["actions"][0]["change"] = (
                    "从已有Trace点位信息自动定位源码并沿用有限调用链补齐语义。"
                )
                return result

        value = frame("1", "app-a")
        value["perfsage_category_1"] = "shader_compilation"
        result = SolutionMiningWorkflow(
            InternalAnalysisAsActionMock(), Settings(max_model_retries=0)
        ).run([value], jank_threshold_ms=16.67)
        errors = result["metadata"]["validation_history"][0]
        self.assertTrue(any("内部分析过程" in item for item in errors))
        rendered = json.dumps(result["solutions"], ensure_ascii=False)
        self.assertNotIn("自动定位源码", rendered)
        self.assertNotIn("补齐语义", rendered)

    def test_unknown_category_fallback_never_emits_internal_analysis_process(self):
        value = frame("generic-process-guard", "app-a")
        value["perfsage_category_1"] = "internal_custom_stall"
        result = SolutionMiningWorkflow(
            MockModelClient(), Settings(enable_model_refinement=False)
        ).run([value], jank_threshold_ms=16.67)
        rendered = json.dumps(result["solutions"], ensure_ascii=False)
        self.assertNotIn("自动定位源码", rendered)
        self.assertNotIn("补齐语义", rendered)
        self.assertIn("不据此给出修改动作", rendered)
        self.assertEqual("insufficient", result["solutions"][0]["recommendation_mode"])

    @unittest.skipUnless(usable_ripgrep()[0], "a working ripgrep is required")
    def test_code_root_is_searched_and_model_cites_source(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "frameworks" / "base" / "RenderNode.java"
            source.parent.mkdir(parents=True)
            source.write_text(
                "class RenderNode { void prepareTree() { FileInputStream.open(); } }\n",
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
            code_change = result["solutions"][0]["code_changes"][0]
            self.assertEqual("RETRIEVED_SOURCE", code_change["location_basis"])
            self.assertEqual(
                "frameworks/base/RenderNode.java",
                code_change["location"]["relative_path"],
            )
            self.assertEqual(1, code_change["location"]["line"])

    @unittest.skipUnless(usable_ripgrep()[0], "a working ripgrep is required")
    def test_rejects_code_change_that_invents_a_symbol(self):
        class InventedSymbolModel(MockModelClient):
            def generate_json(self, messages):
                result = super().generate_json(messages)
                result["solutions"][0]["code_changes"][0]["target_symbol"] = "FakeClass.fakeMethod"
                return result

        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "RenderNode.java"
            source.write_text(
                "class RenderNode { void prepareTree() { FileInputStream.open(); } }\n",
                encoding="utf-8",
            )
            value = frame("1", "app-a")
            value["evidence_1"] = "android.view.RenderNode.prepareTree发生同步IO（影响时差10ms）"
            result = SolutionMiningWorkflow(
                InventedSymbolModel(), Settings(max_model_retries=0)
            ).run(
                [value], jank_threshold_ms=16.67, code_roots=[Path(temp_dir)]
            )
            self.assertEqual("deterministic_code_pattern", result["solutions"][0]["generation_source"])
            self.assertTrue(result["solutions"][0]["code_changes"])
            self.assertTrue(
                any(
                    "target_symbol不在引用源码中" in error
                    for error in result["metadata"]["validation_history"][0]
                )
            )

    @unittest.skipUnless(usable_ripgrep()[0], "a working ripgrep is required")
    def test_trace_point_to_one_hop_code_level_recommendation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "FrameCoordinator.java").write_text(
                "class FrameCoordinator { void prepareFrame() { loadState(); draw(); } }\n",
                encoding="utf-8",
            )
            (root / "StateStore.java").write_text(
                "class StateStore { void loadState() { FileInputStream.open(); } }\n",
                encoding="utf-8",
            )
            context = {
                "schema_version": "1.0",
                "frame_key": {"trace_path_id": "public-trace", "function_name": "7"},
                "scene": {"app_name": "public-app", "test_scene_name": "启动", "atom_scene_operation": "首帧"},
                "root_causes": [{
                    "root_cause_id": "ROOT-IO", "perfsage_category": "io_blocking",
                    "rank": 1, "cause": "主线程同步IO", "impact_ms": 9.0,
                    "evidence": "android.view.FrameCoordinator.prepareFrame执行同步IO（影响时差9ms）",
                    "source": "codrax",
                }],
                "frame_metrics": {"function_cost_ms": 25.0, "matched_function_name": "base-7", "matched_function_cost_ms": 15.0},
                "diagnostic_context": {"call_stack_functions": ["android.view.FrameCoordinator.prepareFrame"]},
                "comparison": {"matched_status": "基线未丢帧", "matched_trace_path_id": "public-base", "match_reason": "同场景"},
            }
            index_path = root / "index.sqlite"
            from perfsage.code_index import CodeIndex
            CodeIndex(index_path).build([root])
            result = SolutionMiningWorkflow(MockModelClient(), Settings()).run(
                [{"perfsage_context": json.dumps(context)}],
                jank_threshold_ms=16.67,
                code_roots=[root],
                code_index_path=index_path,
            )
            self.assertEqual("READY_FOR_REVIEW", result["status"])
            self.assertGreaterEqual(result["metadata"]["code_context"]["source_hit_count"], 2)
            io_changes = [
                item for item in result["solutions"][0]["code_changes"]
                if item["change_type"] == "cache"
            ]
            self.assertTrue(io_changes)
            self.assertEqual("StateStore.java", io_changes[0]["location"]["relative_path"])
            self.assertIn("缓存失效", " ".join(io_changes[0]["preconditions"]))
            self.assertEqual([], result["solutions"][0]["missing_code_context"])

    def test_model_omission_falls_back_and_every_frame_gets_recommendation(self):
        class EmptyPortfolioModel(ModelClient):
            def generate_json(self, messages):
                return {
                    "schema_version": 1,
                    "status": "READY_FOR_REVIEW",
                    "summary": "unstable empty output",
                    "solutions": [],
                    "deferred_root_causes": [],
                }

        frames = [frame(str(index), "app-a") for index in range(1, 4)]
        portfolio = SolutionMiningWorkflow(
            EmptyPortfolioModel(), Settings(max_model_retries=0)
        ).run(frames, jank_threshold_ms=16.67)
        attached = attach_solution_portfolio({"overview": {}}, portfolio)

        self.assertEqual("READY_FOR_REVIEW", portfolio["status"])
        self.assertEqual(3, len(attached["solutions"]["frame"]))
        self.assertNotIn("aggregate_id", json.dumps(portfolio, ensure_ascii=False))
        self.assertTrue(
            all(
                card[0]["generation_source"] == "deterministic_pattern"
                for card in attached["solutions"]["frame"].values()
            )
        )

    def test_model_call_failure_is_not_reported_as_unstable_output(self):
        class UnavailableModel(ModelClient):
            def generate_json(self, messages):
                raise ModelError("socket access denied")

        portfolio = SolutionMiningWorkflow(
            UnavailableModel(), Settings(max_model_retries=0)
        ).run([frame("1", "app-a")], jank_threshold_ms=16.67)
        self.assertIn("程序已将相同建议跨帧归并", portfolio["summary"])
        self.assertNotIn("模型输出不稳定", portfolio["summary"])
        self.assertEqual("MODEL_CALL_ERROR", portfolio["metadata"]["model_fallback_reason"])

    def test_same_frame_advice_is_promoted_only_after_bottom_up_merge(self):
        first = frame("1", "app-a")
        second = frame("2", "app-a")
        for value in (first, second):
            value["io_files_json_1"] = json.dumps([
                {"path": "/data/user/0/example/shared_prefs/state.xml", "count": 3}
            ])
        second["root_cause_id_1"] = "ROOT-IO-ANOTHER"
        second["atom_scene_operation"] = "页面切换"

        portfolio = SolutionMiningWorkflow(MockModelClient(), Settings()).run(
            [first, second], jank_threshold_ms=16.67
        )

        self.assertEqual(1, len(portfolio["solutions"]))
        self.assertEqual("test_scene", portfolio["solutions"][0]["scope"]["level"])
        self.assertEqual(2, portfolio["solutions"][0]["evidence_summary"]["affected_frames"])
        self.assertEqual(2, portfolio["solutions"][0]["evidence_summary"]["root_cause_count"])

    def test_harmony_uses_separate_knowledge_and_rejects_code_roots(self):
        workflow = SolutionMiningWorkflow(
            MockModelClient(), Settings(enable_model_refinement=False), knowledge_platform="harmony"
        )
        self.assertEqual("harmony", workflow.patterns[0]["platform"])
        with self.assertRaises(SolutionMiningError):
            workflow.run([frame("1", "app-a")], jank_threshold_ms=16.67, code_roots=[Path(".")])

    def test_rejects_restatement_and_priority_fallback_selects_real_intervention(self):
        class RestatementModel(MockModelClient):
            def generate_json(self, messages):
                result = super().generate_json(messages)
                result["solutions"][0]["actions"] = [
                    {"step": 1, "change": "减少worker线程的耗时", "implementation_hint": "继续优化"}
                ]
                return result

        value = frame("1", "app-a")
        value["perfsage_category_1"] = "priority_inversion"
        value["codrax_cause_1"] = "worker线程优先级翻转"
        value["blocking_threads_json_1"] = json.dumps([
            {"thread_name": "worker", "cost": 9.0, "running_time": 1.0, "runnable_time": 7.0,
             "sleep_time": 0.5, "io_time": 0.0, "d_time": 0.0, "priority": 120, "mean_supply": 0.45}
        ])
        result = SolutionMiningWorkflow(
            RestatementModel(), Settings(max_model_retries=0)
        ).run([value], jank_threshold_ms=16.67)
        self.assertEqual("deterministic_pattern", result["solutions"][0]["generation_source"])
        self.assertTrue(any("只是复述优化目标" in error for error in result["metadata"]["validation_history"][0]))
        rendered = json.dumps(result["solutions"][0], ensure_ascii=False)
        self.assertNotIn("缩减其在关键路径中的归因耗时", rendered)
        self.assertIn("有界优先级继承", rendered)

    def test_portfolio_carries_official_knowledge_source(self):
        portfolio = SolutionMiningWorkflow(
            MockModelClient(), Settings(enable_model_refinement=False)
        ).run([frame("1", "app-a")], jank_threshold_ms=16.67)
        sources = portfolio["solutions"][0]["official_knowledge_sources"]
        self.assertTrue(sources)
        self.assertTrue(sources[0]["url"].startswith("https://developer.android.com/"))

    def test_reference_materials_are_capped_and_source_first(self):
        portfolio = SolutionMiningWorkflow(
            MockModelClient(), Settings(enable_model_refinement=False)
        ).run([frame("1", "app-a")], jank_threshold_ms=16.67)
        refs = portfolio["solutions"][0]["reference_materials"]
        self.assertTrue(refs)
        self.assertLessEqual(len(refs), 3)
        kinds = [item["kind"] for item in refs]
        self.assertEqual("aosp_source", kinds[0])
        if "documentation" in kinds:
            first_doc = kinds.index("documentation")
            self.assertTrue(all(kind == "aosp_source" for kind in kinds[:first_doc]))


if __name__ == "__main__":
    unittest.main()
