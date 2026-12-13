"""
Handler para processar mensagens do Telegram
"""
import json
import logging
from functools import cache
from typing import TypedDict

import httpx

from src.services.errors import InvalidReceiptError, RetryableReceiptError

logger = logging.getLogger(__name__)


@cache
def _http_client() -> httpx.Client:
    return httpx.Client()


class TelegramUpdate(TypedDict):
    update_id: int
    chat_id: int
    user_id: int
    message_id: int
    message_date: int
    file_id: str
    caption: str


class TelegramHandler:
    """Interpreta updates e envia requisições à API do Telegram."""

    def __init__(self, bot_token: str) -> None:
        self.bot_token = bot_token
        self.base_url = f"https://api.telegram.org/bot{bot_token}"

    @staticmethod
    def parse_update(body: str) -> TelegramUpdate | None:
        """Extrai os dados de um update com foto."""
        try:
            update = json.loads(body)
            message = update["message"]
            update_id, user_id = update["update_id"], message["from"]["id"]
            chat_id, message_id, message_date = message["chat"]["id"], message["message_id"], message["date"]
            file_id = message["photo"][-1]["file_id"]
            caption = message.get("caption", "")
            if any(type(value) is not int or value <= 0 for value in (update_id, user_id, message_id, message_date)):
                return None
            if type(chat_id) is not int or not chat_id:
                return None
            if not isinstance(file_id, str) or not file_id.strip() or len(file_id) > 1024:
                return None
            if not isinstance(caption, str):
                return None
            return {
                "update_id": update_id, "user_id": user_id, "chat_id": chat_id,
                "message_id": message_id, "message_date": message_date,
                "file_id": file_id, "caption": caption,
            }
        except (ValueError, TypeError, KeyError, IndexError):
            return None

    def download_photo(self, file_id: str) -> bytes:
        """Baixa a foto identificada no update."""
        try:
            client = _http_client()
            response = client.get(f"{self.base_url}/getFile", params={"file_id": file_id})
            response.raise_for_status()
            file_path = response.json()["result"]["file_path"]
            response = client.get(f"https://api.telegram.org/file/bot{self.bot_token}/{file_path}")
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in {400, 404, 413}:
                raise InvalidReceiptError("telegram_file_unavailable") from None
            raise RetryableReceiptError("telegram_http_error") from None
        except (httpx.RequestError, ValueError, TypeError, KeyError):
            raise RetryableReceiptError("telegram_download_error") from None
        if not response.content:
            raise InvalidReceiptError("empty_telegram_file")
        return response.content

    def send_message(self, chat_id: int, text: str, reply_to_message_id: int | None = None) -> None:
        """
        Envia mensagem de texto para o usuário

        Args:
            chat_id: ID do chat
            text: Texto da mensagem
            reply_to_message_id: ID da mensagem a responder (opcional)
        """
        try:
            payload = {
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "Markdown"
            }

            if reply_to_message_id:
                payload["reply_to_message_id"] = reply_to_message_id

            response = _http_client().post(f"{self.base_url}/sendMessage", json=payload)
            response.raise_for_status()
            logger.info("Mensagem enviada ao Telegram")

        except httpx.HTTPError as e:
            logger.error("Erro ao enviar mensagem (%s)", type(e).__name__)
        except Exception as e:
            logger.error("Erro inesperado ao enviar mensagem (%s)", type(e).__name__)
