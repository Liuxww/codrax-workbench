import unittest

from perfsage.evaluation import score_portfolio
from perfsage.knowledge_lifecycle import approve_card, validate_pending_card


class EvaluationTest(unittest.TestCase):
    def test_scorecard_and_pending_lifecycle(self):
        portfolio = {"metadata": {"model_attempts": 0}, "solutions": [{"recommendation_status": "confirmed", "recommendation_level": "mechanism", "root_cause_refs": [{"frame_key": "f1"}]}]}
        self.assertEqual(1.0, score_portfolio(portfolio, [{"frame_key": "f1"}])["formal_advice_coverage"])
        card = {"schema_version": 1, "id": "pending-card", "platform": "android16", "categories": ["io_blocking"], "candidate_actions": ["x"], "required_checks": [], "prohibited_claims": [], "recovery_ratio": {"low": 0.1, "high": 0.2}}
        self.assertTrue(validate_pending_card(card)["valid"])
        self.assertEqual("verified", approve_card(card, reviewer="expert")["review_status"])


if __name__ == "__main__":
    unittest.main()
