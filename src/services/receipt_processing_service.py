"""Serviço de aplicação para processar uma nota fiscal enviada via Telegram."""
import logging
from dataclasses import dataclass
from collections.abc import Callable
from typing import Any

from src.notion.client import NotionClient
from src.processing.openai_client import OpenAIClient
from src.processing.receipt_parser import ReceiptParser, looks_like_truncated_json
from src.telegram.handler import TelegramHandler

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReceiptProcessingResult:
    """Resultado do processamento de uma nota."""

    response_body: dict[str, Any]
    user_message: str | None = None


class ReceiptProcessingService:
    """Orquestra o processamento completo da nota fiscal."""

    def __init__(
        self,
        telegram: TelegramHandler,
        openai: OpenAIClient,
        notion_database_id: str,
        notion_token: str,
        notion_client_factory: Callable[[str, str], NotionClient] = NotionClient,
    ) -> None:
        self.telegram = telegram
        self.openai = openai
        self.notion_database_id = notion_database_id
        self.notion_token = notion_token
        self.notion_client_factory = notion_client_factory

    def process_receipt(
        self,
        chat_id: int,
        message_id: int,
        photos: list[dict[str, Any]],
        caption: str,
    ) -> ReceiptProcessingResult:
        """Processa uma foto de um update já autorizado."""
        payment_method, manual_date = ReceiptParser.parse_caption(caption)

        logger.info("Processando foto")

        if not payment_method:
            valid_options = ", ".join(ReceiptParser.list_payment_methods())
            return ReceiptProcessingResult(
                user_message=(
                    "❌ Envie a foto com a forma de pagamento na legenda.\n\n"
                    f"Opções válidas: {valid_options}"
                ),
                response_body={"ok": False, "error": "Missing or invalid payment method"},
            )

        self.telegram.send_message(
            chat_id,
            f"⏳ Processando sua nota fiscal com pagamento em *{payment_method}*... Isso pode levar alguns segundos.",
            message_id
        )

        image_bytes = self.telegram.download_photo(photos)
        if not image_bytes:
            return ReceiptProcessingResult(
                user_message="❌ Falha ao baixar a imagem. Tente novamente.",
                response_body={"ok": False, "error": "Failed to download image"},
            )

        extracted_data = self.openai.extract_receipt_data(image_bytes)
        if not extracted_data:
            return ReceiptProcessingResult(
                user_message="❌ Falha ao processar a imagem com OpenAI. Tente novamente.",
                response_body={"ok": False, "error": "OpenAI processing failed"},
            )

        products = ReceiptParser.parse_openai_response(
            extracted_data,
            payment_method,
            override_date=manual_date,
        )
        if not products:
            if looks_like_truncated_json(extracted_data):
                return ReceiptProcessingResult(
                    user_message=(
                        "❌ A IA retornou uma resposta incompleta ao processar a nota. "
                        "Tente enviar a imagem novamente."
                    ),
                    response_body={"ok": False, "error": "Truncated OpenAI JSON response"},
                )

            return ReceiptProcessingResult(
                user_message="❌ Não foi possível extrair produtos da nota fiscal. Verifique se a imagem está legível.",
                response_body={"ok": False, "error": "No products found"},
            )

        logger.info(f"Extraídos {len(products)} produtos")

        try:
            notion_client = self.notion_client_factory(self.notion_database_id, self.notion_token)
            insert_result = notion_client.insert_products(products)
        except Exception as exc:
            logger.error("Falha na integração com Notion (%s)", type(exc).__name__)
            return ReceiptProcessingResult(
                user_message=(
                    "❌ Não foi possível conectar ao Notion agora. "
                    "Tente novamente em alguns minutos."
                ),
                response_body={"ok": False, "error": "Notion integration failed"},
            )

        success_msg = f"✅ *{insert_result['success']} produtos cadastrados com sucesso!*"
        if insert_result["failed"] > 0:
            error_details = "\n".join(f"• {err}" for err in insert_result["errors"][:3])
            success_msg += f"\n\n⚠️ {insert_result['failed']} produtos falharam:\n{error_details}"
            if len(insert_result["errors"]) > 3:
                success_msg += f"\n\n_... e mais {len(insert_result['errors']) - 3} erro(s)_"

        return ReceiptProcessingResult(
            user_message=success_msg,
            response_body={
                "ok": True,
                "products_inserted": insert_result["success"],
                "products_failed": insert_result["failed"],
            },
        )
