import json
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from perfsage.config import Settings
from perfsage.model import OpenAICompatibleClient
from perfsage.model import ModelError, _parse_json_content


class _Response:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def read(self):
        return json.dumps(
            {
                "model": "deepseek-v4-flash",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": '{"ok": true}'},
                    }
                ],
                "usage": {},
            }
        ).encode("utf-8")


class ModelClientTest(unittest.TestCase):
    def test_extracts_one_complete_json_object_after_short_prefix(self):
        self.assertEqual({"ok": True}, _parse_json_content('结果如下：\n{"ok": true}'))

    def test_does_not_repair_truncated_json(self):
        with self.assertRaises(ModelError) as captured:
            _parse_json_content('{"ok": true')
        self.assertIn("response_chars", str(captured.exception))

    def test_configured_api_slots_define_parallelism_and_run_concurrently(self):
        profile = {
            "endpoint": "https://api.deepseek.com/chat/completions",
            "name": "deepseek-v4-flash",
            "api_key": "test-only",
            "timeout_seconds": 10,
            "max_tokens": 100,
            "thinking": "disabled",
        }
        client = OpenAICompatibleClient(Settings(
            model_apis=(dict(profile), dict(profile)),
            runtime_mode="external_validation",
            external_model=True,
        ))
        active = 0
        max_active = 0
        lock = threading.Lock()

        def urlopen(request, timeout):
            nonlocal active, max_active
            with lock:
                active += 1
                max_active = max(max_active, active)
            try:
                time.sleep(0.05)
                return _Response()
            finally:
                with lock:
                    active -= 1

        with patch("perfsage.model.urllib.request.urlopen", side_effect=urlopen):
            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(
                    client.generate_json,
                    [[{"role": "user", "content": "return json"}]] * 2,
                ))

        self.assertEqual(2, client.parallelism)
        self.assertEqual(2, max_active)
        self.assertEqual([{"ok": True}, {"ok": True}], results)

    @patch("perfsage.model.urllib.request.urlopen", return_value=_Response())
    def test_sends_explicit_thinking_mode_when_configured(self, mocked_urlopen):
        settings = Settings(
            model_endpoint="https://api.deepseek.com/chat/completions",
            model_name="deepseek-v4-flash",
            model_thinking="disabled",
            runtime_mode="external_validation",
            external_model=True,
        )

        result = OpenAICompatibleClient(settings).generate_json(
            [{"role": "user", "content": "return json"}]
        )

        self.assertEqual({"ok": True}, result)
        request = mocked_urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual({"type": "disabled"}, payload["thinking"])

    @patch("perfsage.model.urllib.request.urlopen", return_value=_Response())
    def test_omits_thinking_mode_for_other_compatible_models(self, mocked_urlopen):
        settings = Settings(
            model_endpoint="https://qwen.example/chat/completions",
            model_name="qwen",
            runtime_mode="internal",
            internal_model_hosts=("qwen.example",),
        )

        OpenAICompatibleClient(settings).generate_json(
            [{"role": "user", "content": "return json"}]
        )

        request = mocked_urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertNotIn("thinking", payload)


if __name__ == "__main__":
    unittest.main()
