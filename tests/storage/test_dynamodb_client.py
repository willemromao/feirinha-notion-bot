import unittest
from unittest.mock import patch

from botocore.exceptions import ClientError

from src.services.errors import RetryableReceiptError
from src.storage.dynamodb_client import DynamoDBClient


def error(code):
    return ClientError({"Error": {"Code": code, "Message": "test"}}, "UpdateItem")


class DynamoDBCheckpointsTest(unittest.TestCase):
    def setUp(self):
        with patch("src.storage.dynamodb_client._table") as table:
            self.store = DynamoDBClient("test")
            self.table = table.return_value

    def test_acquire_uses_single_conditional_write_to_claim_expired_lock(self):
        self.table.update_item.return_value = {"Attributes": {"owner": "new-owner"}}
        self.assertEqual(self.store.acquire(123, "new-owner", "fingerprint"), {"owner": "new-owner"})
        args = self.table.update_item.call_args.kwargs
        self.assertIn("lock_until <= :now", args["ConditionExpression"])
        self.assertIn("ADD attempts", args["UpdateExpression"])
        self.assertEqual(args["ExpressionAttributeValues"][":lease"] - args["ExpressionAttributeValues"][":now"], 210)
        self.table.get_item.assert_not_called()

    def test_conditional_conflict_respects_legacy_completed_and_active_records(self):
        self.table.update_item.side_effect = error("ConditionalCheckFailedException")
        for item in ({"processed_at": 1}, {"state": "COMPLETED"}):
            self.table.get_item.return_value = {"Item": item}
            self.assertIsNone(self.store.acquire(123, "owner", "fingerprint"))
        self.table.get_item.return_value = {"Item": {
            "state": "PROCESSING", "job_fingerprint": "fingerprint", "owner": "someone-else",
        }}
        with self.assertRaises(RetryableReceiptError):
            self.store.acquire(123, "owner", "fingerprint")

    def test_sdk_error_stops_acquisition(self):
        self.table.update_item.side_effect = error("AccessDeniedException")
        with self.assertRaises(ClientError):
            self.store.acquire(123, "owner", "fingerprint")
        self.table.get_item.assert_not_called()

    def test_owner_loss_prevents_local_checkpoint_change(self):
        item = {"state": "PROCESSING", "owner": "old", "confirmed_count": 0}
        self.table.put_item.side_effect = error("ConditionalCheckFailedException")
        with self.assertRaises(ClientError):
            self.store.save(item, confirmed_count=1)
        self.assertEqual(item["confirmed_count"], 0)
        args = self.table.put_item.call_args.kwargs
        self.assertIn("#owner = :owner", args["ConditionExpression"])
        self.assertIn("lock_until > :now", args["ConditionExpression"])

    def test_completed_checkpoint_expires_without_product_data(self):
        item = {
            "state": "PROCESSING", "owner": "owner", "lock_until": 210, "products_json": "[]",
            "notion_target": "target", "confirmed_count": 2, "in_flight_index": None,
        }
        with patch("src.storage.dynamodb_client.time.time", return_value=100):
            self.store.save(item, state="COMPLETED")
        self.assertEqual(item["ttl"], 100 + 14 * 86400)
        self.assertEqual(item["confirmed_count"], 2)
        for name in ("products_json", "notion_target", "in_flight_index", "owner", "lock_until"):
            self.assertNotIn(name, item)
