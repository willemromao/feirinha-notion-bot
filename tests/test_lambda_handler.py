import json
import unittest
from unittest.mock import patch

from src import lambda_handler
from src.runtime_secrets import SecretConfigurationError
from src.services.receipt_processing_service import ReceiptProcessingResult

SETTINGS = {
    "TELEGRAM_SECRET_TOKEN": "webhook-secret",
    "TELEGRAM_BOT_TOKEN": "bot-token",
    "AUTHORIZED_USER_ID": "789",
    "OPENAI_API_KEY": "openai-token",
    "NOTION_DATABASE_ID": "notion-db",
    "NOTION_TOKEN": "notion-token",
}
PHOTOS = [{"file_id": "file"}]


class LambdaHandlerTests(unittest.TestCase):
    def setUp(self):
        self.event = {
            "headers": {"x-telegram-bot-api-secret-token": "webhook-secret"},
            "body": json.dumps({
                "update_id": 123,
                "message": {
                    "chat": {"id": 456},
                    "from": {"id": 789},
                    "message_id": 321,
                    "photo": PHOTOS,
                    "caption": "pix",
                },
            }),
        }

    @patch.object(lambda_handler, "load_runtime_settings", return_value=SETTINGS)
    def test_rejects_invalid_secret(self, load):
        response = lambda_handler.lambda_handler({"headers": {}}, None)
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(json.loads(response["body"]), {"ok": False, "error": "Unauthorized"})
        load.assert_called_once_with()

    @patch.object(lambda_handler, "load_runtime_settings", side_effect=SecretConfigurationError)
    def test_fails_closed_when_ssm_is_unavailable(self, load):
        response = lambda_handler.lambda_handler(self.event, None)
        self.assertEqual(response["statusCode"], 503)
        self.assertEqual(json.loads(response["body"]), {"ok": False, "error": "Service unavailable"})
        load.assert_called_once_with()

    @patch.object(lambda_handler, "dynamodb_table_name", return_value="test-updates")
    @patch.object(lambda_handler, "load_runtime_settings", return_value=SETTINGS)
    @patch.object(lambda_handler, "DynamoDBClient")
    @patch.object(lambda_handler, "ReceiptProcessingService")
    @patch("src.telegram.handler.TelegramHandler.send_message")
    def test_processes_only_authorized_new_updates(self, send, service, dynamodb, load, table):
        db = dynamodb.return_value
        db.is_processed.return_value = False
        body = {"ok": True, "products_inserted": 2, "products_failed": 0}
        service.return_value.process_receipt.return_value = ReceiptProcessingResult(body, "Produtos cadastrados")

        response = lambda_handler.lambda_handler(self.event, None)

        self.assertEqual(json.loads(response["body"]), body)
        self.assertEqual(service.call_args.kwargs["notion_database_id"], "notion-db")
        self.assertEqual(service.call_args.kwargs["notion_token"], "notion-token")
        service.return_value.process_receipt.assert_called_once_with(456, 321, PHOTOS, "pix")
        send.assert_called_once_with(456, "Produtos cadastrados", 321)
        db.mark_as_processed.assert_called_once_with(123)
        load.assert_called_once_with()
        table.assert_called_once_with()

        service.reset_mock()
        send.reset_mock()
        db.reset_mock()
        db.is_processed.return_value = True
        response = lambda_handler.lambda_handler(self.event, None)
        self.assertEqual(json.loads(response["body"])["message"], "Already processed")
        service.assert_not_called()
        db.mark_as_processed.assert_not_called()
        send.assert_not_called()

        db.is_processed.return_value = False
        load.return_value = {**SETTINGS, "AUTHORIZED_USER_ID": "987"}
        response = lambda_handler.lambda_handler(self.event, None)
        self.assertEqual(json.loads(response["body"])["message"], "User not authorized")
        service.assert_not_called()
        db.mark_as_processed.assert_called_once_with(123)
        send.assert_called_once_with(456, "❌ Você não está autorizado a usar este bot.", 321)
