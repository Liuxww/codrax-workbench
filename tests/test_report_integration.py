import unittest

from perfsage.report_integration import attach_solution_portfolio


class ReportIntegrationTest(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
