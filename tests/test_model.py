import json
import unittest
from unittest.mock import patch

from perfsage.config import Settings
from perfsage.model import OpenAICompatibleClient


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
