import unittest

from perfsage.evidence import EvidenceChecker
from perfsage.schemas import IssueCard


class EvidenceCheckerTest(unittest.TestCase):
    def test_missing_critical_evidence_skips_model(self):
        issue = IssueCard.from_dict(
            {
                "issue_id": "x",
                "scenario": "cold_start",
                "build_id": "b",
                "metrics": [{"name": "startup", "current": 10, "unit": "ms"}],
            }
        )
        result = EvidenceChecker().check(issue)
        self.assertFalse(result.sufficient)
        self.assertIn("关键路径", result.missing)
        self.assertIn("代码锚点", result.missing)


if __name__ == "__main__":
    unittest.main()

