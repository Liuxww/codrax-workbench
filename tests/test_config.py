import json
import tempfile
import unittest
from pathlib import Path

from perfsage.config import Settings, load_redaction_salt


class ConfigTest(unittest.TestCase):
    def test_loads_nested_json_config(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "model": {
                            "endpoint": "https://example/chat/completions",
                            "name": "test-model",
                            "api_key": "secret",
                            "external": True,
                        },
                        "workflow": {
                            "max_model_retries": 2,
                            "category_aliases": {"主线程IO阻塞": "io_blocking"},
                        },
                        "external_validation": {"redaction_salt": "private-salt"},
                    }
                ),
                encoding="utf-8",
            )
            settings = Settings.from_file(path)
            self.assertEqual("test-model", settings.model_name)
            self.assertEqual(2, settings.max_model_retries)
            self.assertTrue(settings.external_model)
            self.assertEqual(
                "io_blocking", settings.category_aliases["主线程IO阻塞"]
            )
            self.assertEqual("private-salt", load_redaction_salt(path))


if __name__ == "__main__":
    unittest.main()
