import unittest

from perfsage.conflicts import detect_solution_conflicts


class ConflictTest(unittest.TestCase):
    def test_detects_priority_risk_without_proposing_a_number(self):
        result = detect_solution_conflicts([{
            "scope": {"key": "app"}, "conflict_tags": ["priority_seesaw"],
        }])
        self.assertEqual("priority_seesaw", result[0]["tag"])


if __name__ == "__main__":
    unittest.main()
