"""Autenticação do webhook e autorização do remetente."""
import hmac
from collections.abc import Mapping


def validate_telegram_request(headers: Mapping[str, object], expected_token: str) -> bool:
    """Compara o segredo recebido com o segredo do ambiente."""
    received_token = headers.get("x-telegram-bot-api-secret-token", "")
    return bool(expected_token) and isinstance(received_token, str) and hmac.compare_digest(
        received_token.encode(), expected_token.encode()
    )


def is_authorized_user(user_id: int, authorized_user: str) -> bool:
    """Verifica o ID do único usuário autorizado no ambiente."""
    return str(user_id) == authorized_user.strip()
