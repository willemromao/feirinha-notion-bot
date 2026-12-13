"""Recebe updates do Telegram e publica trabalhos na fila do ambiente."""
import base64
import binascii
import json
import logging
import os
import time
from functools import cache
from typing import Any

import boto3
from botocore.client import BaseClient

from src.domain.receipt_job import JOB_MAX_AGE, ReceiptJob
from src.processing.receipt_caption import list_payment_methods, parse_caption
from src.release_health import PROBE_EVENT, probe
from src.runtime_secrets import configure_logging, load_runtime_settings
from src.telegram.handler import TelegramHandler
from src.telegram.security import is_authorized_user, validate_telegram_request

configure_logging()
logger = logging.getLogger(__name__)


@cache
def _sqs() -> BaseClient:
    return boto3.client("sqs")


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Valida o update antes de confirmar seu envio ao SQS."""
    if event == PROBE_EVENT:
        return probe("webhook", context)
    try:
        settings = load_runtime_settings()
        headers = event.get("headers") or {}
        if not validate_telegram_request(headers, settings["TELEGRAM_SECRET_TOKEN"]):
            return create_response(200, {"ok": False, "error": "Unauthorized"})

        body = event.get("body", "{}")
        if event.get("isBase64Encoded"):
            try:
                body = base64.b64decode(body, validate=True).decode("utf-8")
            except (binascii.Error, TypeError, ValueError):
                return create_response(200, {"ok": True, "message": "Update ignored"})

        update = TelegramHandler.parse_update(body)
        if update is None or not 0 <= time.time() - update["message_date"] < JOB_MAX_AGE:
            return create_response(200, {"ok": True, "message": "Update ignored"})

        if not is_authorized_user(update["user_id"], settings["AUTHORIZED_USER_ID"]):
            TelegramHandler(settings["TELEGRAM_BOT_TOKEN"]).send_message(
                update["chat_id"], "❌ Você não está autorizado a usar este bot.", update["message_id"]
            )
            return create_response(200, {"ok": True, "message": "User not authorized"})

        payment_method, manual_date = parse_caption(update["caption"])
        if not payment_method:
            options = ", ".join(list_payment_methods())
            TelegramHandler(settings["TELEGRAM_BOT_TOKEN"]).send_message(
                update["chat_id"],
                "❌ Envie a foto com a forma de pagamento na legenda.\n\n"
                f"Opções válidas: {options}",
                update["message_id"],
            )
            return create_response(200, {"ok": False, "error": "Missing or invalid payment method"})

        job = ReceiptJob(
            update["update_id"], update["user_id"], update["chat_id"], update["message_id"],
            update["message_date"], update["file_id"], payment_method, manual_date,
        )
        _sqs().send_message(QueueUrl=os.environ["RECEIPT_QUEUE_URL"], MessageBody=job.encode())
        logger.info("env=%s update_id=%s state=QUEUED", os.environ.get("APP_ENV"), job.update_id)
        return create_response(200, {"ok": True, "message": "Queued"})
    except Exception as exc:
        logger.error("env=%s state=WEBHOOK_FAILED exception=%s", os.environ.get("APP_ENV"), type(exc).__name__)
        return create_response(503, {"ok": False, "error": "Service unavailable"})


def create_response(status_code: int, body: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }
