"""Retrieve the bot configuration from its environment's Parameter Store entry."""
import json
import os
import time
from functools import cache, lru_cache
from typing import Any

import boto3
from botocore.client import BaseClient
from botocore.exceptions import BotoCoreError, ClientError

CACHE_SECONDS = 300
REQUIRED_SETTINGS = {
    "TELEGRAM_BOT_TOKEN", "TELEGRAM_SECRET_TOKEN", "OPENAI_API_KEY",
    "AUTHORIZED_USER_ID", "NOTION_DATABASE_ID", "NOTION_TOKEN",
}


class SecretConfigurationError(RuntimeError):
    """The runtime configuration is unavailable or invalid."""


def parameter_name(environment: str) -> str:
    if environment not in {"dev", "prod"}:
        raise SecretConfigurationError("Invalid application environment")
    return f"/feirinha-notion-bot/{environment}/bot-config"


def validate_settings(settings: object) -> dict[str, str]:
    if not isinstance(settings, dict) or set(settings) != REQUIRED_SETTINGS or any(
        not isinstance(value, str) or not value.strip() for value in settings.values()
    ):
        raise SecretConfigurationError("Invalid Parameter Store configuration")
    user = settings["AUTHORIZED_USER_ID"].strip()
    if not user.isascii() or not user.isdecimal():
        raise SecretConfigurationError("Invalid authorized user")
    return settings


@cache
def _ssm_client() -> BaseClient:
    return boto3.client("ssm")


def _read_parameter(name: str) -> dict[str, Any]:
    try:
        return _ssm_client().get_parameter(Name=name, WithDecryption=True)["Parameter"]
    except (BotoCoreError, ClientError, KeyError):
        raise SecretConfigurationError("Could not read Parameter Store configuration") from None


def read_settings(environment: str) -> dict[str, str]:
    parameter = _read_parameter(parameter_name(environment))
    if parameter.get("Type") != "SecureString":
        raise SecretConfigurationError("Expected a SecureString parameter")
    try:
        settings = json.loads(parameter["Value"])
    except (KeyError, TypeError, ValueError):
        raise SecretConfigurationError("Invalid Parameter Store configuration") from None
    return validate_settings(settings)


@lru_cache(maxsize=1)
def _cached_settings(environment: str, cache_window: int) -> dict[str, str]:
    return read_settings(environment)


def load_runtime_settings() -> dict[str, str]:
    environment = os.environ.get("APP_ENV", "")
    if os.environ.get("SSM_PARAMETER_PATH") != parameter_name(environment):
        raise SecretConfigurationError("Parameter Store path does not match APP_ENV")
    return _cached_settings(environment, int(time.monotonic() // CACHE_SECONDS)).copy()


def log_level() -> str:
    return os.environ.get("LOG_LEVEL", "INFO")


def dynamodb_table_name() -> str:
    table_name = os.environ.get("DYNAMODB_TABLE_NAME")
    if not table_name:
        raise ValueError("DYNAMODB_TABLE_NAME não configurada")
    return table_name


def configure_logging() -> None:
    """Configura logs da aplicação sem URLs ou payloads de integrações."""
    import logging

    logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
    logging.getLogger().setLevel(log_level())
    for name in ("httpx", "httpcore", "botocore", "boto3", "notion_client"):
        logging.getLogger(name).setLevel(logging.WARNING)
