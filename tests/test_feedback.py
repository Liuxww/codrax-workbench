import tempfile
import unittest
from pathlib import Path

from perfsage.feedback import FeedbackStore, knowledge_patch_candidates


class FeedbackTest(unittest.TestCase):
    def test_append_only_feedback_and_pending_patch(self):
        with tempfile.TemporaryDirectory() as directory:
            store = FeedbackStore(Path(directory) / "feedback.jsonl")
            store.record({"solution_fingerprint": "f1", "status": "implemented_ineffective", "reason": "memory regression", "trace": "must-drop"})
            self.assertEqual(1, store.summary()["implemented_ineffective"])
            self.assertEqual("pending", knowledge_patch_candidates(store.read())[0]["review_status"])
            self.assertNotIn("trace", str(store.read()))


if __name__ == "__main__":
    unittest.main()
