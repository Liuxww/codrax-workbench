import json
import tempfile
import unittest
from pathlib import Path

from perfsage.config import Settings, load_redaction_salt, validate_runtime_settings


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
                            "thinking": "disabled",
                        },
                        "workflow": {
                            "max_model_retries": 2,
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
            self.assertEqual("external_validation", settings.runtime_mode)
            self.assertEqual("disabled", settings.model_thinking)
            self.assertEqual("private-salt", load_redaction_salt(path))

    def test_internal_mode_rejects_unallowlisted_endpoint(self):
        with self.assertRaisesRegex(ValueError, "allowlisted"):
            validate_runtime_settings(Settings(model_endpoint="https://api.deepseek.com/chat", runtime_mode="internal", internal_model_hosts=("qwen.example",)))


if __name__ == "__main__":
    unittest.main()
