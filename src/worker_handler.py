"""Executa entregas SQS da fila de recibos do ambiente."""
import logging
import os
import time
from typing import Any

from src.domain.receipt_job import JOB_MAX_AGE, ReceiptJob
from src.processing.openai_client import OpenAIClient
from src.release_health import PROBE_EVENT, probe
from src.runtime_secrets import configure_logging, dynamodb_table_name, load_runtime_settings
from src.services.errors import InvalidReceiptError, ReceiptNeedsReview, RetryableReceiptError
from src.services.receipt_processing_service import ReceiptProcessingService
from src.storage.dynamodb_client import DynamoDBClient
from src.telegram.handler import TelegramHandler
from src.telegram.security import is_authorized_user

configure_logging()
logger = logging.getLogger(__name__)


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event == PROBE_EVENT:
        return probe("worker", context)
    failures: list[dict[str, str]] = []
    environment = os.environ.get("APP_ENV", "")
    expected_arn = os.environ["RECEIPT_QUEUE_ARN"]
    for record in event["Records"]:
        if record.get("eventSource") != "aws:sqs" or record.get("eventSourceARN") != expected_arn:
            raise ValueError("Unexpected event source")
        try:
            job = ReceiptJob.decode(record["body"])
        except (KeyError, ValueError, TypeError):
            logger.warning("env=%s state=INVALID_JOB", environment)
            continue
        if not 0 <= time.time() - job.message_date < JOB_MAX_AGE:
            logger.warning("env=%s update_id=%s state=STALE_JOB", environment, job.update_id)
            failures.append({"itemIdentifier": record["messageId"]})
            continue
        try:
            settings = load_runtime_settings()
            if not is_authorized_user(job.user_id, settings["AUTHORIZED_USER_ID"]):
                logger.warning("env=%s update_id=%s state=UNAUTHORIZED", environment, job.update_id)
                continue
            service = ReceiptProcessingService(
                TelegramHandler(settings["TELEGRAM_BOT_TOKEN"]),
                OpenAIClient(settings["OPENAI_API_KEY"]),
                DynamoDBClient(dynamodb_table_name()),
                settings["NOTION_DATABASE_ID"].strip(),
                settings["NOTION_TOKEN"].strip(),
                environment,
            )
            service.process(job, f"{context.aws_request_id}:{record['messageId']}", context.get_remaining_time_in_millis)
        except InvalidReceiptError:
            logger.warning("env=%s update_id=%s state=INVALID_JOB", environment, job.update_id)
        except (ReceiptNeedsReview, RetryableReceiptError) as exc:
            logger.warning("env=%s update_id=%s retry_reason=%s", environment, job.update_id, str(exc))
            failures.append({"itemIdentifier": record["messageId"]})
        except Exception as exc:
            logger.error("env=%s update_id=%s exception=%s", environment, job.update_id, type(exc).__name__)
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}
