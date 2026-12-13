"""Chamadas à API do Telegram usadas pelas ferramentas de operação."""
from typing import Any

import httpx


def telegram_request(token: str, method: str, payload: dict[str, str] | None = None) -> Any:
    response = httpx.post(f"https://api.telegram.org/bot{token}/{method}", json=payload, timeout=15)
    response.raise_for_status()
    body = response.json()
    if body.get("ok") is not True:
        raise ValueError("Telegram rejeitou a operação")
    return body["result"]
