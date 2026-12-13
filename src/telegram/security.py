"""
Módulo de segurança para validação de requests do Telegram
"""
from runtime_secrets import get_setting
import hmac
import logging
from typing import Optional

logger = logging.getLogger(__name__)


def validate_telegram_request(headers: dict) -> bool:
    """
    Valida se o request vem do Telegram verificando o secret token

    Args:
        headers: Dicionário com os headers do request

    Returns:
        bool: True se válido, False caso contrário
    """
    expected_token = get_setting('TELEGRAM_SECRET_TOKEN', '')
    received_token = headers.get('x-telegram-bot-api-secret-token', '')

    if not expected_token:
        logger.error("TELEGRAM_SECRET_TOKEN não configurado")
        return False

    is_valid = isinstance(received_token, str) and hmac.compare_digest(
        received_token.encode(), expected_token.encode()
    )
    if not is_valid:
        logger.warning("Token inválido recebido")

    return is_valid


def is_authorized_user(user_id: int) -> bool:
    """Check the Telegram user ID configured for this environment."""
    authorized_user = get_setting("AUTHORIZED_USER_ID", "").strip()
    if not authorized_user.isascii() or not authorized_user.isdecimal():
        logger.error("AUTHORIZED_USER_ID inválido")
        return False

    is_authorized = str(user_id) == authorized_user
    if not is_authorized:
        logger.warning("Acesso negado para usuário")
    return is_authorized


def get_user_notion_config(user_id: int) -> Optional[dict[str, str]]:
    """Return the Notion configuration for the authorized Telegram user."""
    if get_setting("AUTHORIZED_USER_ID", "").strip() != str(user_id):
        return None

    database_id = get_setting("NOTION_DATABASE_ID", "").strip()
    token = get_setting("NOTION_TOKEN", "").strip()
    if not database_id or not token:
        logger.error("NOTION_DATABASE_ID ou NOTION_TOKEN não configurado")
        return None

    return {"database_id": database_id, "token": token}
