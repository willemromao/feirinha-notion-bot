"""
Cliente para integração com Notion API
"""
import logging
from typing import Any

from notion_client import Client

from src.domain.product import ValidatedProduct
from src.notion.schema import build_notion_properties, resolve_product_emoji, validate_database_schema

logger = logging.getLogger(__name__)


class _NotionSession:
    """Mantém uma conexão Notion por ambiente de execução Lambda."""

    def __init__(self) -> None:
        self._token: str | None = None
        self._client: Client | None = None

    def client_for(self, token: str) -> Client:
        if self._client is None or self._token != token:
            client = Client(auth=token)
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

    def insert_products(self, products: list[ValidatedProduct]) -> dict[str, Any]:
        """
        Insere múltiplos produtos na base Notion

        Args:
            products: Lista de produtos validados

        Returns:
            Dicionário com resultado da operação:
            {
                "success": int,
                "failed": int,
                "errors": list[str]
            }
        """
        result = {
            "success": 0,
            "failed": 0,
            "errors": []
        }

        for idx, product in enumerate(products):
            try:
                self._insert_single_product(product)
                result["success"] += 1
                logger.info("Produto %d/%d inserido", idx + 1, len(products))
            except Exception as e:
                result["failed"] += 1
                error_msg = f"Erro ao inserir '{product.produto}' ({type(e).__name__})"
                result["errors"].append(error_msg)
                logger.error("Falha ao inserir produto %d (%s)", idx + 1, type(e).__name__)

        return result

    def _insert_single_product(self, product: ValidatedProduct) -> None:
        """
        Insere um único produto na base Notion

        Args:
            product: Produto validado
        """
        self.client.pages.create(
            parent={"database_id": self.database_id},
            icon={"type": "emoji", "emoji": resolve_product_emoji(product)},
            properties=build_notion_properties(product)
        )

    def _validate_database_properties(self) -> None:
        """
        Valida a presença e o tipo das propriedades obrigatórias.
        """
        database = self.client.databases.retrieve(self.database_id)
        db_properties = database.get("properties", {})
        validate_database_schema(db_properties)
        logger.info("Schema da database do Notion validado com sucesso")
