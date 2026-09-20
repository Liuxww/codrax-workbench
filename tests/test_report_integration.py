import unittest

from perfsage.frame_data import FrameDataAdapter
from perfsage.report_integration import attach_cross_scope_mining, attach_solution_portfolio, attach_unified_case_analyses, build_issue_list_from_frames


class ReportIntegrationTest(unittest.TestCase):
    def test_unified_case_analysis_is_projected_into_all_six_page_scope_slots(self):
        problem = {
            "problem_id": "wait-1", "title": "主线程等待Worker增加",
            "description": "Worker等待CPU时间增加", "result_type": "phenomenon",
            "action": "检查同一时间段竞争CPU的后台线程并延后非关键任务。",
            "scope": {"app_name": "地图", "test_scene_name": "拖动地图",
                      "operation_ordinal": 1, "atom_scene_operation": "拖动"},
            "impact": {"affected_frames": 7, "affected_frame_keys": ["t::%d" % i for i in range(7)],
                       "expected_benefit_frames": 4},
            "wait_change_evidence": {"example_pairs": [{
                "target": {"duration_ms": 18}, "baseline": {"duration_ms": 6}
            }]},
            "evidence": [{"frame_key": "t::0", "signature": ["wait", "main", "Worker"]}],
        }
        analysis = {"schema_version": "unified_case_analysis/0.1", "scope": {},
                    "problems": [problem], "review": {"total_jank_frames": 9}}
        result = attach_unified_case_analyses({"overview": {}, "frame": {"items": []}}, [analysis])
        data = result["progressive_diagnosis"]
        self.assertEqual("unified", data["mode"])
        self.assertEqual(7, data["issue_cases"][0]["impact"]["affected_frames"])
        self.assertIn("增加 12.00 ms", data["issue_cases"][0]["why"])
        self.assertEqual(1, len(data["scope_views"]["application"]))
        self.assertEqual(1, len(data["scope_views"]["test_case"]))
        self.assertEqual(1, len(data["scope_views"]["operation"]))
        self.assertEqual(1, len(data["scope_views"]["root_cause"]))

    def test_unified_pending_observation_is_not_promoted_to_main_problem(self):
        clue = {"problem_id": "clue", "title": "某区间帧量变化", "scope": {"app_name": "相册"},
                "impact": {"affected_frames": 3, "affected_frame_keys": ["a", "b", "c"]}}
        analysis = {"schema_version": "unified_case_analysis/0.1", "problems": [clue]}
        data = attach_unified_case_analyses({"overview": {}, "frame": {"items": []}}, [analysis])["progressive_diagnosis"]
        self.assertEqual([], data["issue_cases"])
        self.assertEqual(1, len(data["pending_observations"]))

    def test_issue_list_is_built_from_real_normalized_frame_causes(self):
        rows = [
            {
                "trace_path_id": "trace-a", "function_name": "frame-1", "function_cost": 24,
                "matched_status": "基线未丢帧", "app_name": "桌面", "test_scene_name": "滑动",
                "atom_scene_operation": "快速滑动", "codrax_cause_1": "RenderThread调度延迟",
                "root_cause_id_1": "schedule-delay", "perfsage_category_1": "cpu_scheduling_delay",
                "cause_source_1": "rule_confirmed", "evidence_1": "Runnable增加8ms（影响时差8ms）",
            },
            {
                "trace_path_id": "trace-b", "function_name": "frame-2", "function_cost": 26,
                "matched_status": "基线未丢帧", "app_name": "桌面", "test_scene_name": "滑动",
                "atom_scene_operation": "快速滑动", "codrax_cause_1": "RenderThread调度延迟",
                "root_cause_id_1": "schedule-delay", "perfsage_category_1": "cpu_scheduling_delay",
                "cause_source_1": "codrax_validated", "evidence_1": "Runnable增加10ms（影响时差10ms）",
            },
        ]
        issues = build_issue_list_from_frames(FrameDataAdapter().build(rows))
        self.assertEqual(1, len(issues))
        self.assertEqual(2, issues[0]["affected_frames"])
        self.assertEqual("调度性能", issues[0]["owner_domain"])
        self.assertEqual(["trace-a::frame-1", "trace-b::frame-2"], issues[0]["representative_frame_keys"])
        self.assertIn("Runnable增加8ms", issues[0]["evidence_summary"])

    def test_cross_scope_evidence_is_separate_and_frame_drilldown_is_preserved(self):
        report = {"overview": {}, "frame": {}}
        insight = {
            "insight_id": "outlier-1", "schema_version": "unused", "drilldown_keys": {
                "trace_path_id": "trace-a", "function_name": "frame-1"
            },
        }
        result = attach_cross_scope_mining(
            report,
            {"overall_status": "suspect", "summary": {"valid": 2, "suspect": 1, "invalid": 0}},
            {"schema_version": "cross_scope_insight_result/0.1", "insights": [insight], "thresholds": {}},
            {"version": {"results": [{"lens": "io_file"}]}, "operation": {"results": []}},
        )
        self.assertEqual("suspect", result["overview"]["cross_scope_summary"]["quality_status"])
        self.assertEqual([insight], result["cross_scope_mining"]["frame_insights"]["trace-a::frame-1"])
        self.assertNotIn("cross_scope_mining", report)

    def test_grouped_solution_is_projected_to_each_frame_with_frame_specific_gain(self):
        report = {"overview": {}, "frame": {}}
        portfolio = {
            "solutions": [{
                "solution_id": "shared-io",
                "title": "异步化读取",
                "scope": {"level": "overview", "key": "all"},
                "evidence_summary": {
                    "affected_frames": 2,
                    "affected_frame_keys": ["trace-a::1", "trace-b::2"],
                },
                "estimated_result": {
                    "optimizable_ms": {"low": 5, "high": 10},
                    "per_frame_optimizable_ms": {
                        "trace-a::1": {"low": 2, "high": 4},
                        "trace-b::2": {"low": 3, "high": 6},
                    },
                },
            }],
        }
        result = attach_solution_portfolio(report, portfolio)
        frame_slots = result["solutions"]["frame"]
        self.assertEqual({"low": 2, "high": 4}, frame_slots["trace-a::1"][0]["optimizable_ms"])
        self.assertEqual({"low": 3, "high": 6}, frame_slots["trace-b::2"][0]["optimizable_ms"])
        self.assertEqual("shared-io", frame_slots["trace-a::1"][0]["solution_id"])

    def test_frame_gain_is_ordered_capped_and_zero_interval_is_unknown(self):
        report = {"overview": {}, "frame": {"items": [
            {"frame_key": "trace-a::1", "target": {"frame_duration_ms": 20}},
            {"frame_key": "trace-b::2", "target": {"frame_duration_ms": 18}},
        ]}}
        portfolio = {"solutions": [{
            "solution_id": "invalid-range", "title": "修复", "scope": {"level": "overview", "key": "all"},
            "evidence_summary": {"affected_frames": 2, "affected_frame_keys": ["trace-a::1", "trace-b::2"]},
            "estimated_result": {
                "optimizable_ms": {"low": 30, "high": 10},
                "per_frame_optimizable_ms": {
                    "trace-a::1": {"low": 30, "high": 10},
                    "trace-b::2": {"low": 0, "high": 0},
                },
            },
        }]}
        result = attach_solution_portfolio(report, portfolio)
        self.assertEqual({"low": 10.0, "high": 20.0}, result["solutions"]["frame"]["trace-a::1"][0]["optimizable_ms"])
        self.assertEqual({}, result["solutions"]["frame"]["trace-b::2"][0]["optimizable_ms"])
        self.assertEqual({"low": 10.0, "high": 30.0}, result["solutions"]["overview"][0]["optimizable_ms"])

    def test_solutions_are_routed_by_scope_without_mutating_input(self):
        report = {"overview": {}, "frame": {}}
        portfolio = {
            "status": "READY_FOR_REVIEW",
            "summary": "这是版本级方案总结",
            "solutions": [
                {
                    "solution_id": "s1",
                    "rank": 1,
                    "title": "系统方案",
                    "mechanism": "削峰",
                    "scope": {"level": "overview", "key": "all"},
                    "evidence_summary": {"affected_frames": 5, "root_causes": ["调度延迟"]},
                    "estimated_result": {
                        "optimizable_ms": {"low": 2, "high": 5},
                        "fully_solved_frames": {"low": 1, "high": 3},
                    },
                    "target": {},
                    "actions": [],
                    "risks": [],
                    "validation": [],
                    "missing_code_context": [],
                    "risk_level": "medium",
                },
                {
                    "solution_id": "s2",
                    "title": "应用方案",
                    "scope": {"level": "app", "key": "相机"},
                    "evidence_summary": {},
                    "estimated_result": {},
                },
                {
                    "solution_id": "s3",
                    "rank": 3,
                    "title": "高覆盖系统建议",
                    "scope": {"level": "overview", "key": "all"},
                    "evidence_summary": {"affected_frames": 12},
                    "estimated_result": {},
                },
                {
                    "solution_id": "s4",
                    "title": "帧级建议",
                    "scope": {"level": "frame", "key": "trace-a::frame-1"},
                    "evidence_summary": {"affected_frames": 1},
                    "estimated_result": {},
                },
            ],
        }
        result = attach_solution_portfolio(report, portfolio)
        overview = result["overview"]["optimization_solutions"]
        self.assertEqual(2, len(overview))
        self.assertEqual(["s3", "s1"], [item["solution_id"] for item in overview])
        self.assertNotIn("priority_score", overview[0])
        self.assertEqual(1, len(result["solutions"]["app"]["相机"]))
        self.assertEqual("s4", result["solutions"]["frame"]["trace-a::frame-1"][0]["solution_id"])
        self.assertEqual("这是版本级方案总结", result["solution_summary"])
        self.assertNotIn("optimization_solutions", report["overview"])

    def test_report_selection_hides_rejected_candidates_but_keeps_audit_data(self):
        portfolio = {
            "metadata": {"report_recommendation_selection": {
                "candidate_count": 2, "selected_count": 1, "excluded_count": 1,
                "limit": 5, "minimum_score": 45,
            }},
            "solutions": [
                {
                    "solution_id": "selected",
                    "scope": {"level": "overview", "key": "all"},
                    "report_selection": {"selected": True, "reason": "selected"},
                    "recommendation_priority": {"score": 72},
                    "evidence_summary": {"affected_frames": 9},
                },
                {
                    "solution_id": "generic",
                    "scope": {"level": "overview", "key": "all"},
                    "report_selection": {"selected": False, "reason": "below_quality_threshold"},
                    "recommendation_priority": {"score": 31},
                    "evidence_summary": {"affected_frames": 20},
                },
            ],
        }
        result = attach_solution_portfolio({"overview": {}}, portfolio)
        self.assertEqual(
            ["selected"],
            [item["solution_id"] for item in result["overview"]["optimization_solutions"]],
        )
        self.assertEqual(2, len(result["overview"]["root_cause_solution_candidates"]))
        self.assertEqual(
            1, result["overview"]["root_cause_solution_selection"]["excluded_count"]
        )


if __name__ == "__main__":
    unittest.main()
