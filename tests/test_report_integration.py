import unittest

from perfsage.report_integration import attach_solution_portfolio


class ReportIntegrationTest(unittest.TestCase):
    def test_solutions_are_routed_by_scope_without_mutating_input(self):
        report = {"overview": {}, "frame": {}}
        portfolio = {
            "status": "READY_FOR_REVIEW",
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
                    "priority_score": 70,
                },
                {
                    "solution_id": "s2",
                    "title": "应用方案",
                    "scope": {"level": "app", "key": "相机"},
                    "evidence_summary": {},
                    "estimated_result": {},
                },
            ],
        }
        result = attach_solution_portfolio(report, portfolio)
        self.assertEqual(1, len(result["overview"]["optimization_solutions"]))
        self.assertEqual(1, len(result["solutions"]["app"]["相机"]))
        self.assertNotIn("optimization_solutions", report["overview"])


if __name__ == "__main__":
    unittest.main()
