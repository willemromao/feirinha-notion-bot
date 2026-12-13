"""Adapta requisições do API Gateway ao processamento de recibos."""
import json
import logging
from typing import Any

from src.processing.openai_client import OpenAIClient
from src.runtime_secrets import SecretConfigurationError, dynamodb_table_name, load_runtime_settings, log_level
from src.services.receipt_processing_service import ReceiptProcessingService
from src.storage.dynamodb_client import DynamoDBClient
from src.telegram.handler import TelegramHandler
from src.telegram.security import is_authorized_user, validate_telegram_request

logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logging.getLogger().setLevel(log_level())
for client_logger in ("httpx", "httpcore", "botocore", "boto3", "notion_client"):
    logging.getLogger(client_logger).setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Autentica o webhook e encaminha updates de fotos autorizados."""
    telegram = None
    update_data = None
    try:
        settings = load_runtime_settings()
        if not validate_telegram_request(event.get("headers") or {}, settings["TELEGRAM_SECRET_TOKEN"]):
            logger.warning("Request não autorizado (token inválido)")
            return create_response(200, {"ok": False, "error": "Unauthorized"})

        telegram = TelegramHandler(settings["TELEGRAM_BOT_TOKEN"])
        update_data = telegram.parse_update(event.get("body", "{}"))
        if not update_data:
            return create_response(200, {"ok": True, "message": "Update ignored"})

        update_id = update_data["update_id"]
        chat_id = update_data["chat_id"]
        message_id = update_data["message_id"]
        if update_id:
            db_client = DynamoDBClient(dynamodb_table_name())
            if db_client.is_processed(update_id):
                logger.info("Update já processado")
                return create_response(200, {"ok": True, "message": "Already processed"})
            db_client.mark_as_processed(update_id)

        if not is_authorized_user(update_data["user_id"], settings["AUTHORIZED_USER_ID"]):
            logger.warning("Acesso negado para usuário")
            telegram.send_message(chat_id, "❌ Você não está autorizado a usar este bot.", message_id)
            return create_response(200, {"ok": True, "message": "User not authorized"})

        service = ReceiptProcessingService(
            telegram=telegram,
            openai=OpenAIClient(settings["OPENAI_API_KEY"]),
            notion_database_id=settings["NOTION_DATABASE_ID"].strip(),
            notion_token=settings["NOTION_TOKEN"].strip(),
        )
        result = service.process_receipt(chat_id, message_id, update_data["photo"], update_data["caption"])
        if result.user_message:
            telegram.send_message(chat_id, result.user_message, message_id)
        return create_response(200, result.response_body)

    except SecretConfigurationError:
        logger.error("Configuração do Parameter Store indisponível")
        return create_response(503, {"ok": False, "error": "Service unavailable"})
    except Exception as exc:
        logger.error("Erro crítico (%s)", type(exc).__name__)
        if telegram is not None and update_data is not None:
            telegram.send_message(
                update_data["chat_id"],
                "❌ Erro interno ao processar sua solicitação. Tente novamente mais tarde.",
                update_data["message_id"],
            )
        return create_response(200, {"ok": False, "error": "Internal error"})


def create_response(status_code: int, body: dict[str, Any]) -> dict[str, Any]:
    """Cria a resposta JSON do API Gateway."""
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }
