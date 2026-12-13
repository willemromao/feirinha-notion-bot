import json
import os
import time
import unittest
from unittest.mock import patch

from src import lambda_handler
from src.domain.receipt_job import ReceiptJob
from src.runtime_secrets import SecretConfigurationError

SETTINGS = {
    "TELEGRAM_SECRET_TOKEN": "webhook-secret",
    "TELEGRAM_BOT_TOKEN": "bot-token",
    "AUTHORIZED_USER_ID": "789",
    "OPENAI_API_KEY": "openai-token",
    "NOTION_DATABASE_ID": "notion-db",
    "NOTION_TOKEN": "notion-token",
}


@patch.dict(os.environ, {"RECEIPT_QUEUE_URL": "test-queue", "APP_ENV": "dev"})
@patch.object(lambda_handler, "load_runtime_settings", return_value=SETTINGS)
@patch.object(lambda_handler, "_sqs")
class LambdaHandlerTests(unittest.TestCase):
    def setUp(self):
        self.update = {
            "update_id": 123,
            "message": {
                "chat": {"id": 456},
                "from": {"id": 789},
                "message_id": 321,
                "date": int(time.time()),
                "photo": [{"file_id": "thumbnail"}, {"file_id": "full"}],
                "caption": "pix\n01/12/26",
            },
        }

    def invoke(self, token="webhook-secret"):
        return lambda_handler.lambda_handler({
            "headers": {"x-telegram-bot-api-secret-token": token},
            "body": json.dumps(self.update),
        }, None)

    def test_queues_only_minimal_validated_data(self, sqs, load):
        response = self.invoke()
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(json.loads(response["body"])["message"], "Queued")
        envelope = sqs.return_value.send_message.call_args.kwargs
        self.assertEqual(envelope["QueueUrl"], "test-queue")
        self.assertEqual(ReceiptJob.decode(envelope["MessageBody"]), ReceiptJob(
            123, 789, 456, 321, self.update["message"]["date"], "full", "Pix", "2026-12-01",
        ))
        self.assertNotIn("token", envelope["MessageBody"])

    def test_invalid_secret_and_malformed_update_do_not_enqueue(self, sqs, load):
        self.assertEqual(json.loads(self.invoke("bad")["body"])["error"], "Unauthorized")
        self.update.pop("update_id")
        self.assertEqual(json.loads(self.invoke()["body"])["message"], "Update ignored")
        sqs.assert_not_called()

    @patch("src.telegram.handler.TelegramHandler.send_message")
    def test_unauthorized_user_and_missing_caption_do_not_enqueue(self, send, sqs, load):
        self.update["message"]["from"]["id"] = 111
        self.assertEqual(json.loads(self.invoke()["body"])["message"], "User not authorized")
        self.update["message"]["from"]["id"] = 789
        self.update["message"]["caption"] = ""
        self.assertEqual(json.loads(self.invoke()["body"])["error"], "Missing or invalid payment method")
        self.assertEqual(send.call_count, 2)
        sqs.assert_not_called()

    def test_queue_and_configuration_errors_are_retryable_http_errors(self, sqs, load):
        sqs.return_value.send_message.side_effect = RuntimeError
        self.assertEqual(self.invoke()["statusCode"], 503)
        sqs.reset_mock()
        load.side_effect = SecretConfigurationError
        self.assertEqual(self.invoke()["statusCode"], 503)
        sqs.assert_not_called()
