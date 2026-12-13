"""Aquisição e checkpoints condicionais na tabela de updates."""
import json
import time
from dataclasses import asdict
from functools import lru_cache
from typing import Any

import boto3
from boto3.resources.base import ServiceResource
from botocore.exceptions import ClientError

from src.domain.product import ValidatedProduct
from src.domain.receipt_job import JOB_MAX_AGE
from src.services.errors import InvalidReceiptError, RetryableReceiptError

LEASE_SECONDS = 210
ITEM_BUDGET_BYTES = 350 * 1024


@lru_cache(maxsize=1)
def _table(table_name: str) -> ServiceResource:
    return boto3.resource("dynamodb").Table(table_name)


class DynamoDBClient:
    def __init__(self, table_name: str) -> None:
        self.table = _table(table_name)

    def acquire(self, update_id: int, owner: str, fingerprint: str) -> dict[str, Any] | None:
        key = {"update_id": str(update_id)}
        now = int(time.time())
        try:
            result = self.table.update_item(
                Key=key,
                ConditionExpression=(
                    "attribute_not_exists(update_id) OR "
                    "(job_fingerprint = :fingerprint AND "
                    "(#state = :failed OR (#state = :processing AND lock_until <= :now)))"
                ),
                UpdateExpression=(
                    "SET #state = :processing, #owner = :owner, lock_until = :lease, "
                    "updated_at = :now, created_at = if_not_exists(created_at, :now), "
                    "job_fingerprint = :fingerprint ADD attempts :one"
                ),
                ExpressionAttributeNames={"#state": "state", "#owner": "owner"},
                ExpressionAttributeValues={
                    ":failed": "FAILED", ":processing": "PROCESSING", ":now": now,
                    ":owner": owner, ":lease": now + LEASE_SECONDS, ":one": 1,
                    ":fingerprint": fingerprint,
                },
                ReturnValues="ALL_NEW",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
            existing = self.table.get_item(Key=key, ConsistentRead=True).get("Item")
            if existing is None:
                raise RetryableReceiptError("checkpoint_changed") from None
            state = existing.get("state")
            if state in {"COMPLETED", "REJECTED"} or (state is None and "processed_at" in existing):
                return None
            if state == "NEEDS_REVIEW":
                return existing
            if existing.get("job_fingerprint") != fingerprint:
                raise InvalidReceiptError("update_payload_changed") from None
            raise RetryableReceiptError("lock_busy") from None
        return result["Attributes"]

    def save(self, item: dict[str, Any], **changes: Any) -> None:
        """Substitui o checkpoint somente enquanto esta execução detém o lock."""
        now = int(time.time())
        updated = {**item, **changes, "updated_at": now}
        if updated["state"] != "PROCESSING":
            updated.pop("owner")
            updated.pop("lock_until")
        if updated["state"] in {"COMPLETED", "REJECTED"}:
            updated["ttl"] = now + JOB_MAX_AGE
            updated.pop("products_json", None)
            updated.pop("notion_target", None)
            updated.pop("in_flight_index", None)
        self.table.put_item(
            Item=updated,
            ConditionExpression="#state = :processing AND #owner = :owner AND lock_until > :now",
            ExpressionAttributeNames={"#state": "state", "#owner": "owner"},
            ExpressionAttributeValues={
                ":processing": "PROCESSING", ":owner": item["owner"], ":now": now,
            },
        )
        item.update(updated)
        for removed in ("owner", "lock_until", "products_json", "notion_target", "in_flight_index"):
            if removed not in updated:
                item.pop(removed, None)

    def save_extraction(self, item: dict[str, Any], products: list[ValidatedProduct], target: str) -> None:
        try:
            payload = json.dumps([asdict(product) for product in products], ensure_ascii=False, allow_nan=False)
        except ValueError:
            raise InvalidReceiptError("invalid_product_number") from None
        # Allow space for metadata and subsequent checkpoints.
        if len(payload.encode()) > ITEM_BUDGET_BYTES:
            raise InvalidReceiptError("extraction_too_large")
        self.save(item, products_json=payload, notion_target=target, confirmed_count=0, in_flight_index=None)
