"""
Cliente para integração com Notion API
"""
import logging
from typing import Any

from notion_client import Client
from notion_client.errors import APIErrorCode, APIResponseError

from src.domain.product import ValidatedProduct
from src.notion.schema import (
    PROCESSING_ID_PROPERTY,
    build_notion_properties,
    resolve_product_emoji,
    validate_database_schema,
)
from src.services.errors import RetryableReceiptError

logger = logging.getLogger(__name__)


class _NotionSession:
    """Mantém uma conexão Notion por ambiente de execução Lambda."""

    def __init__(self) -> None:
        self._token: str | None = None
        self._client: Client | None = None

    def client_for(self, token: str) -> Client:
        if self._client is None or self._token != token:
            client = Client(auth=token, timeout_ms=8000)
            if self._client is not None:
                self._client.close()
            self._client = client
            self._token = token
        return self._client


_session = _NotionSession()


class NotionClient:
    """Cliente para inserir produtos na base Notion"""

    def __init__(self, database_id: str, token: str) -> None:
        if not token:
            raise ValueError("token do Notion não configurado")
        if not database_id:
            raise ValueError("database_id do Notion não configurado")

        self.client = _session.client_for(token)
        self.database_id = database_id
        self._validate_database_properties()

    def create_product(self, product: ValidatedProduct, processing_id: str) -> None:
        """Cria uma página com o identificador determinístico do produto."""
        properties = build_notion_properties(product)
        properties[PROCESSING_ID_PROPERTY] = {"rich_text": [{"text": {"content": processing_id}}]}
        try:
            page = self.client.pages.create(
                parent={"database_id": self.database_id},
                icon={"type": "emoji", "emoji": resolve_product_emoji(product)},
                properties=properties,
            )
            if not page.get("id"):
                raise ValueError("Notion did not confirm the created page")
        except APIResponseError as exc:
            if exc.code == APIErrorCode.RateLimited:
                raise RetryableReceiptError("notion_rate_limited") from None
            raise

    def count_matching_products(self, processing_id: str) -> int:
        """Distingue zero, uma e múltiplas páginas sem ler todo o resultado."""
        result: dict[str, Any] = self.client.databases.query(
            database_id=self.database_id,
            filter={"property": PROCESSING_ID_PROPERTY, "rich_text": {"equals": processing_id}},
            page_size=2,
        )
        if result["has_more"]:
            return 2
        return len(result["results"])

    def _validate_database_properties(self) -> None:
        database = self.client.databases.retrieve(self.database_id)
        validate_database_schema(database.get("properties", {}), require_processing_id=True)
