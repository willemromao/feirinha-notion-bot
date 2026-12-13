"""Coordena extração, checkpoints, gravação e reconciliação do recibo."""
import json
import logging
from collections.abc import Callable
from hashlib import sha256
from typing import Any

from src.domain.product import ValidatedProduct
from src.domain.receipt_job import ReceiptJob
from src.notion.client import NotionClient
from src.processing.openai_client import OpenAIClient
from src.processing.receipt_parser import ReceiptParser, looks_like_truncated_json
from src.services.errors import InvalidReceiptError, ReceiptNeedsReview, RetryableReceiptError
from src.storage.dynamodb_client import DynamoDBClient
from src.telegram.handler import TelegramHandler

logger = logging.getLogger(__name__)


class ReceiptProcessingService:
    def __init__(
        self,
        telegram: TelegramHandler,
        openai: OpenAIClient,
        store: DynamoDBClient,
        notion_database_id: str,
        notion_token: str,
        environment: str,
        notion_client_factory: Callable[[str, str], NotionClient] = NotionClient,
    ) -> None:
        self.telegram = telegram
        self.openai = openai
        self.store = store
        self.database_id = notion_database_id
        self.notion_token = notion_token
        self.environment = environment
        self.notion_client_factory = notion_client_factory

    def process(self, job: ReceiptJob, owner: str, remaining_ms: Callable[[], int]) -> None:
        item = self.store.acquire(job.update_id, owner, job.fingerprint())
        if item is None:
            self._log(job, {}, "ALREADY_HANDLED")
            return
        if item["state"] == "NEEDS_REVIEW":
            raise ReceiptNeedsReview("review_pending")

        self._log(job, item, "PROCESSING")
        try:
            self._process_owned(job, item, remaining_ms)
        except InvalidReceiptError as exc:
            self.store.save(item, state="REJECTED", reason=str(exc))
            self._log(job, item, "REJECTED")
            if str(exc) == "extraction_too_large":
                self._notify(job, "❌ O recibo tem itens demais para um único envio. Divida a foto em partes.")
            else:
                self._notify(job, "❌ Não foi possível processar este recibo. Envie uma foto legível com a forma de pagamento na legenda.")
        except ReceiptNeedsReview as exc:
            self.store.save(item, state="NEEDS_REVIEW", reason=str(exc))
            self._log(job, item, "NEEDS_REVIEW")
            self._notify(job, f"⚠️ O recibo precisa de revisão. {item.get('confirmed_count', 0)} produtos confirmados.")
            raise
        except RetryableReceiptError as exc:
            self.store.save(item, state="FAILED", reason=str(exc))
            self._log(job, item, "FAILED")
            raise
        else:
            self.store.save(item, state="COMPLETED", reason="completed")
            self._log(job, item, "COMPLETED")
            self._notify(job, f"✅ *{item['confirmed_count']} produtos cadastrados com sucesso!*")

    def _process_owned(
        self, job: ReceiptJob, item: dict[str, Any], remaining_ms: Callable[[], int]
    ) -> None:
        target = sha256(self.database_id.replace("-", "").lower().encode()).hexdigest()
        if "products_json" in item:
            if item["notion_target"] != target:
                raise ReceiptNeedsReview("notion_database_changed")
            products = [ValidatedProduct(**product) for product in json.loads(item["products_json"])]
        else:
            if item["attempts"] == 1:
                self._notify(
                    job,
                    f"⏳ Processando sua nota fiscal com pagamento em *{job.payment_method}*...",
                )
            image = self.telegram.download_photo(job.file_id)
            response = self.openai.extract_receipt_data(image)
            products = (
                ReceiptParser.parse_openai_response(response, job.payment_method, job.manual_date)
                if response else None
            )
            if not products:
                if response and looks_like_truncated_json(response):
                    raise RetryableReceiptError("truncated_openai_response")
                raise InvalidReceiptError("no_valid_products")
            self.store.save_extraction(item, products, target)

        if item["confirmed_count"] == len(products) and item["in_flight_index"] is None:
            return

        self._require_time(remaining_ms)
        try:
            notion = self.notion_client_factory(self.database_id, self.notion_token)
        except Exception:
            raise RetryableReceiptError("notion_schema_unavailable") from None

        for index in range(int(item["confirmed_count"]), len(products)):
            self._require_time(remaining_ms)
            processing_id = f"{job.update_id}:{index}"
            if item["in_flight_index"] is not None:
                if item["in_flight_index"] != index:
                    raise ReceiptNeedsReview("invalid_checkpoint")
                try:
                    matches = notion.count_matching_products(processing_id)
                except Exception:
                    raise RetryableReceiptError("notion_lookup_unavailable") from None
                if matches != 1:
                    raise ReceiptNeedsReview("notion_write_uncertain")
            else:
                self.store.save(item, in_flight_index=index)
                try:
                    notion.create_product(products[index], processing_id)
                except RetryableReceiptError:
                    self.store.save(item, in_flight_index=None)
                    raise
                except Exception:
                    # Preserve the intent so the next attempt only reconciles it.
                    raise RetryableReceiptError("notion_create_unconfirmed") from None
            self.store.save(item, confirmed_count=index + 1, in_flight_index=None)

    @staticmethod
    def _require_time(remaining_ms: Callable[[], int]) -> None:
        if remaining_ms() < 12000:
            raise RetryableReceiptError("worker_deadline")

    def _notify(self, job: ReceiptJob, text: str) -> None:
        try:
            self.telegram.send_message(job.chat_id, text, job.message_id)
        except Exception as exc:
            logger.warning(
                "env=%s update_id=%s state=NOTIFICATION_FAILED exception=%s",
                self.environment, job.update_id, type(exc).__name__,
            )

    def _log(self, job: ReceiptJob, item: dict[str, Any], state: str) -> None:
        logger.info(
            "env=%s update_id=%s attempt=%s state=%s confirmed=%s reason=%s",
            self.environment, job.update_id, item.get("attempts", 0), state,
            item.get("confirmed_count", 0), item.get("reason", "-"),
        )
