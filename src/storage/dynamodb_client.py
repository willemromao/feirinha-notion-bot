"""Rastreia updates já processados no DynamoDB."""
import logging
import time
from functools import lru_cache

import boto3
from boto3.resources.base import ServiceResource
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)
TTL_SECONDS = 7 * 24 * 60 * 60


@lru_cache(maxsize=1)
def _table(table_name: str) -> ServiceResource:
    return boto3.resource("dynamodb").Table(table_name)


class DynamoDBClient:
    def __init__(self, table_name: str) -> None:
        self.table = _table(table_name)

    def is_processed(self, update_id: int) -> bool:
        """Verifica o update, permitindo processamento em caso de erro de leitura."""
        try:
            return "Item" in self.table.get_item(Key={"update_id": str(update_id)})
        except ClientError as exc:
            logger.error("Erro ao verificar update no DynamoDB (%s)", exc.response["Error"]["Code"])
            return False

    def mark_as_processed(self, update_id: int) -> bool:
        """Marca o update com TTL de sete dias."""
        try:
            now = int(time.time())
            self.table.put_item(Item={"update_id": str(update_id), "processed_at": now, "ttl": now + TTL_SECONDS})
            return True
        except ClientError as exc:
            logger.error("Erro ao marcar update no DynamoDB (%s)", exc.response["Error"]["Code"])
            return False
