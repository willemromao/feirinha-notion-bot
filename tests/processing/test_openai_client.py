import unittest
from unittest.mock import Mock, patch

from src.processing.openai_client import OpenAIClient


class OpenAIClientTests(unittest.TestCase):
    def setUp(self):
        self.client = OpenAIClient("test-api-key")

    @patch("src.processing.openai_client._http_client")
    def test_extract_receipt_data_sends_luna_image_request_and_returns_text(self, http_client):
        response = Mock()
        response.json.return_value = {
            "output": [{"content": [{"type": "output_text", "text": "[]"}]}]
        }
        post = http_client.return_value.post
        post.return_value = response

        result = self.client.extract_receipt_data(b"receipt-image")

        self.assertEqual(result, "[]")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer test-api-key")
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["model"], "gpt-6-luna")
        self.assertEqual(payload["reasoning"]["effort"], "low")
        image_input = payload["input"][0]["content"][1]
        self.assertEqual(image_input["type"], "input_image")
        self.assertTrue(image_input["image_url"].startswith("data:image/jpeg;base64,"))

    @patch("src.processing.openai_client._http_client")
    def test_extract_receipt_data_returns_none_when_response_has_no_text(self, http_client):
        response = Mock()
        response.json.return_value = {"output": []}
        post = http_client.return_value.post
        post.return_value = response

        self.assertIsNone(self.client.extract_receipt_data(b"receipt-image"))


if __name__ == "__main__":
    unittest.main()
