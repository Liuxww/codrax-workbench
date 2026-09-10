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
                            "apis": [
                                {"api_key": "slot-one"},
                                {"api_key": "slot-two"},
                            ],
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
            self.assertEqual(2, len(settings.model_apis))
            self.assertEqual(
                "https://example/chat/completions",
                settings.model_apis[1]["endpoint"],
            )
            self.assertEqual("private-salt", load_redaction_salt(path))

    def test_internal_mode_rejects_unallowlisted_endpoint(self):
        with self.assertRaisesRegex(ValueError, "allowlisted"):
            validate_runtime_settings(Settings(model_endpoint="https://api.deepseek.com/chat", runtime_mode="internal", internal_model_hosts=("qwen.example",)))

    def test_deployment_paths_are_owned_and_resolved_by_perfsage_config(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            code_root = Path(temp_dir) / "source"
            code_root.mkdir()
            path = Path(temp_dir) / "config.json"
            path.write_text(json.dumps({
                "runtime": {"mode": "internal", "internal_model_hosts": ["qwen.internal"]},
                "model": {"endpoint": "http://qwen.internal/v1/chat/completions"},
                "workflow": {
                    "code_roots": [str(code_root)],
                    "code_index_path": "cache/test-code-index.sqlite",
                    "knowledge_platform": "android16",
                    "trace_query_timeout_seconds": 12.5,
                    "trace_query_max_rows": 120,
                },
                "report": {
                    "output_path": "outputs/test-report.html",
                    "title": "配置化报告",
                    "jank_threshold_ms": 16.5,
                },
            }), encoding="utf-8")

            settings = Settings.from_file(path)
            self.assertEqual((str(code_root.resolve()),), settings.code_roots)
            self.assertTrue(Path(settings.code_index_path).is_absolute())
            self.assertEqual("配置化报告", settings.report_title)
            self.assertEqual(16.5, settings.jank_threshold_ms)
            self.assertEqual("android16", settings.knowledge_platform)
            self.assertEqual(12.5, settings.trace_query_timeout_seconds)
            self.assertEqual(120, settings.trace_query_max_rows)

    def test_config_rejects_inaccessible_source_root(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "config.json"
            path.write_text(json.dumps({
                "workflow": {
                    "code_roots": [str(Path(temp_dir) / "missing")],
                    "code_index_path": "cache/index.sqlite",
                },
                "report": {"jank_threshold_ms": 16.6667},
            }), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "accessible directory"):
                Settings.from_file(path)


if __name__ == "__main__":
    unittest.main()
