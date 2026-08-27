import json
import os
import tempfile
import unittest
from pathlib import Path

from perfsage.cli import main


ROOT = Path(__file__).resolve().parents[1]


class CliTest(unittest.TestCase):
    def test_cli_creates_output_parent(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "nested" / "proposal.json"
            code = main([
                "analyze",
                str(ROOT / "examples" / "issue_card.json"),
                "--mock",
                "--output",
                str(output),
            ])
            self.assertEqual(0, code)
            self.assertEqual("READY_FOR_REVIEW", json.loads(output.read_text(encoding="utf-8"))["status"])


if __name__ == "__main__":
    unittest.main()
