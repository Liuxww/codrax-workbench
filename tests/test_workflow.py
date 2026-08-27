import json
import unittest
from pathlib import Path

from perfsage.config import Settings
from perfsage.model import MockModelClient
from perfsage.schemas import IssueCard
from perfsage.workflow import OptimizationWorkflow


ROOT = Path(__file__).resolve().parents[1]


class WorkflowTest(unittest.TestCase):
    def test_demo_issue_produces_ranked_solution(self):
        raw = json.loads((ROOT / "examples" / "issue_card.json").read_text(encoding="utf-8"))
        result = OptimizationWorkflow(MockModelClient(), Settings()).run(IssueCard.from_dict(raw))
        self.assertEqual("READY_FOR_REVIEW", result.status)
        self.assertEqual(1, len(result.solutions))
        self.assertEqual(1, result.solutions[0]["rank"])
        self.assertGreater(result.solutions[0]["score"], 0)
        self.assertIn("critical-path-sync-binder", result.metadata["matched_pattern_ids"])

    def test_invalid_model_output_becomes_need_more_evidence(self):
        class BadModel(MockModelClient):
            def generate_json(self, messages):
                return {"status": "READY_FOR_REVIEW", "solutions": []}

        raw = json.loads((ROOT / "examples" / "issue_card.json").read_text(encoding="utf-8"))
        result = OptimizationWorkflow(BadModel(), Settings(max_model_retries=1)).run(IssueCard.from_dict(raw))
        self.assertEqual("NEED_MORE_EVIDENCE", result.status)
        self.assertTrue(result.missing_evidence)


if __name__ == "__main__":
    unittest.main()

