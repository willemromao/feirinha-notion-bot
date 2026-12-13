"""
Handler para processar mensagens do Telegram
"""
import json
import logging
from functools import cache
from typing import Any, TypedDict

import httpx

logger = logging.getLogger(__name__)


@cache
def _http_client() -> httpx.Client:
    return httpx.Client()


class TelegramUpdate(TypedDict):
    update_id: int | None
    chat_id: int
    user_id: int
    message_id: int
    photo: list[dict[str, Any]]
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

            if "message" not in update:
                logger.info("Update não contém mensagem")
                return None

            message = update["message"]

            if "photo" not in message:
                logger.info("Mensagem não contém foto")
                return None

            return {
                "update_id": update.get("update_id"),
                "chat_id": message["chat"]["id"],
                "user_id": message["from"]["id"],
                "message_id": message["message_id"],
                "photo": message["photo"],
                "caption": message.get("caption", ""),
            }

        except json.JSONDecodeError as e:
            logger.error("JSON inválido no update (linha %d, coluna %d)", e.lineno, e.colno)
            return None
        except KeyError:
            logger.error("Estrutura do update inválida")
            return None

    def download_photo(self, photo_array: list[dict[str, Any]]) -> bytes | None:
        """
        Baixa a foto de maior resolução dos servidores do Telegram

        Args:
            photo_array: Array de objetos PhotoSize do Telegram

        Returns:
            Bytes da imagem ou None em caso de erro
        """
        try:
            largest_photo = photo_array[-1]
            file_id = largest_photo["file_id"]

            client = _http_client()
            response = client.get(f"{self.base_url}/getFile", params={"file_id": file_id})
            response.raise_for_status()
            file_info = response.json()

            if not file_info.get("ok"):
                logger.error("Falha ao obter informações do arquivo")
                return None

            file_path = file_info["result"]["file_path"]
            file_url = f"https://api.telegram.org/file/bot{self.bot_token}/{file_path}"

            response = client.get(file_url)
            response.raise_for_status()
            image_bytes = response.content

            logger.info(f"Foto baixada: {len(image_bytes)} bytes")
            return image_bytes

        except httpx.HTTPError as e:
            logger.error("Erro HTTP ao baixar foto (%s)", type(e).__name__)
            return None
        except Exception as e:
            logger.error("Erro inesperado ao baixar foto (%s)", type(e).__name__)
            return None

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
