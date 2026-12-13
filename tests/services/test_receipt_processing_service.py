import json
import unittest
from unittest.mock import Mock, patch

from src.domain.receipt_job import ReceiptJob
from src.services.errors import ReceiptNeedsReview, RetryableReceiptError
from src.services.receipt_processing_service import ReceiptProcessingService
from src.storage.dynamodb_client import DynamoDBClient


class ReceiptProcessingServiceTest(unittest.TestCase):
    def setUp(self):
        self.telegram = Mock()
        self.telegram.download_photo.return_value = b"jpeg"
        self.openai = Mock()
        self.openai.extract_receipt_data.return_value = json.dumps([
            {"Data": "2026-12-13", "Produto": name, "Qnt": 1, "Valor": 5, "Categoria": "Básico"}
            for name in ("Arroz", "Feijão")
        ])
        self.item = {"state": "PROCESSING", "attempts": 1, "owner": "first"}
        self.store = Mock(spec=DynamoDBClient)
        self.store.acquire.return_value = self.item
        self.store.save.side_effect = lambda item, **changes: item.update(changes)
        self.store.save_extraction.side_effect = lambda item, products, target: (
            DynamoDBClient.save_extraction(self.store, item, products, target)
        )
        self.notion = Mock()
        self.factory = Mock(return_value=self.notion)
        self.job = ReceiptJob(123, 789, 456, 321, 1, "photo", "Pix", None)
        self.service = ReceiptProcessingService(
            self.telegram, self.openai, self.store, "database", "token", "dev", self.factory,
        )

    def run_attempt(self):
        return self.service.process(self.job, "owner", lambda: 180000)

    def resume(self):
        self.item.update(state="PROCESSING", attempts=self.item["attempts"] + 1, owner="next")

    def test_retry_before_extraction_then_schema_failure_reuses_persisted_result(self):
        self.telegram.download_photo.side_effect = RetryableReceiptError("telegram_error")
        with self.assertRaises(RetryableReceiptError):
            self.run_attempt()
        self.openai.extract_receipt_data.assert_not_called()
        self.assertEqual(self.item["state"], "FAILED")

        self.resume()
        self.telegram.download_photo.side_effect = None
        self.factory.side_effect = ValueError
        with self.assertRaises(RetryableReceiptError):
            self.run_attempt()
        self.assertIn("products_json", self.item)
        self.notion.create_product.assert_not_called()

        self.resume()
        self.factory.side_effect = None
        self.run_attempt()
        self.openai.extract_receipt_data.assert_called_once()
        self.assertEqual(self.item["state"], "COMPLETED")

    def test_partial_success_with_uncertain_second_write_is_reconciled(self):
        self.notion.create_product.side_effect = [None, TimeoutError]
        with self.assertRaises(RetryableReceiptError):
            self.run_attempt()
        self.assertEqual(self.item["confirmed_count"], 1)
        self.assertEqual(self.item["in_flight_index"], 1)

        self.resume()
        self.notion.count_matching_products.return_value = 1
        self.run_attempt()
        self.assertEqual([c.args[1] for c in self.notion.create_product.call_args_list], ["123:0", "123:1"])
        self.notion.count_matching_products.assert_called_once_with("123:1")
        self.assertEqual(self.item["state"], "COMPLETED")
        self.openai.extract_receipt_data.assert_called_once()

    def test_zero_or_multiple_matches_go_to_review_without_new_write(self):
        self.notion.create_product.side_effect = TimeoutError
        with self.assertRaises(RetryableReceiptError):
            self.run_attempt()
        for matches in (0, 2):
            with self.subTest(matches=matches):
                self.resume()
                self.notion.count_matching_products.return_value = matches
                with self.assertRaises(ReceiptNeedsReview):
                    self.run_attempt()
                self.assertEqual(self.item["state"], "NEEDS_REVIEW")
        self.notion.create_product.assert_called_once()

    def test_definitive_rate_limit_allows_writing_same_item_on_retry(self):
        self.notion.create_product.side_effect = [RetryableReceiptError("notion_rate_limited"), None, None]
        with self.assertRaises(RetryableReceiptError):
            self.run_attempt()
        self.assertIsNone(self.item["in_flight_index"])
        self.resume()
        self.run_attempt()
        self.notion.count_matching_products.assert_not_called()
        self.assertEqual([c.args[1] for c in self.notion.create_product.call_args_list], ["123:0", "123:0", "123:1"])

    def test_extraction_size_limit_stops_before_notion(self):
        with patch("src.storage.dynamodb_client.ITEM_BUDGET_BYTES", 1):
            self.run_attempt()
        self.assertEqual(self.item["state"], "REJECTED")
        self.assertEqual(self.item["reason"], "extraction_too_large")
        self.factory.assert_not_called()
        self.notion.create_product.assert_not_called()

    def test_completed_duplicate_does_not_restart_and_notification_failure_is_ignored(self):
        self.telegram.send_message.side_effect = RuntimeError
        self.run_attempt()
        self.assertEqual(self.item["state"], "COMPLETED")
        self.store.acquire.return_value = None
        self.run_attempt()
        self.assertEqual(self.notion.create_product.call_count, 2)
        self.assertEqual(self.openai.extract_receipt_data.call_count, 1)
