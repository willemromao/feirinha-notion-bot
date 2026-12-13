import importlib.util
import os
import sys
import types
import unittest
from unittest.mock import Mock, patch


PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src"))
try:
    import httpx  # noqa: F401
except ModuleNotFoundError:
    httpx_stub = types.ModuleType("httpx")
    httpx_stub.post = Mock()
    sys.modules["httpx"] = httpx_stub
MODULE_PATH = os.path.join(PROJECT_ROOT, "src", "processing", "openai_client.py")
SPEC = importlib.util.spec_from_file_location("openai_client_module", MODULE_PATH)
OPENAI_CLIENT_MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(OPENAI_CLIENT_MODULE)
OpenAIClient = OPENAI_CLIENT_MODULE.OpenAIClient


class OpenAIClientTests(unittest.TestCase):
    def setUp(self):
        self.client = OpenAIClient.__new__(OpenAIClient)
        self.client.api_key = "test-api-key"

    @patch.object(OPENAI_CLIENT_MODULE.httpx, "post")
    def test_extract_receipt_data_sends_luna_image_request_and_returns_text(self, post):
        response = Mock()
        response.json.return_value = {
            "output": [{"content": [{"type": "output_text", "text": "[]"}]}]
        }
        post.return_value = response

        result = self.client.extract_receipt_data(b"receipt-image")

        self.assertEqual(result, "[]")
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["model"], "gpt-6-luna")
        self.assertEqual(payload["reasoning"]["effort"], "low")
        image_input = payload["input"][0]["content"][1]
        self.assertEqual(image_input["type"], "input_image")
        self.assertTrue(image_input["image_url"].startswith("data:image/jpeg;base64,"))

    @patch.object(OPENAI_CLIENT_MODULE.httpx, "post")
    def test_extract_receipt_data_returns_none_when_response_has_no_text(self, post):
        response = Mock()
        response.json.return_value = {"output": []}
        post.return_value = response

        self.assertIsNone(self.client.extract_receipt_data(b"receipt-image"))


if __name__ == "__main__":
    unittest.main()
