"""Retrieve the bot configuration from its environment's Parameter Store entry."""
import json
import os
import time
from functools import lru_cache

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


def validate_settings(settings: dict) -> dict[str, str]:
    if not isinstance(settings, dict) or set(settings) != REQUIRED_SETTINGS or any(
        not isinstance(value, str) or not value.strip() for value in settings.values()
    ):
        raise SecretConfigurationError("Invalid Parameter Store configuration")
    user = settings["AUTHORIZED_USER_ID"].strip()
    if not user.isascii() or not user.isdecimal():
        raise SecretConfigurationError("Invalid authorized user")
    return settings


def _read_parameter(name: str) -> dict:
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError

    try:
        return boto3.client("ssm").get_parameter(Name=name, WithDecryption=True)["Parameter"]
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


def get_setting(name: str, default: str | None = None) -> str | None:
    path = os.environ.get("SSM_PARAMETER_PATH")
    if path is None:
        # Supports local tests and publishing the new code before switching AWS.
        return os.environ.get(name, default)

    environment = os.environ.get("APP_ENV", "")
    if path != parameter_name(environment):
        raise SecretConfigurationError("Parameter Store path does not match APP_ENV")
    return _cached_settings(environment, int(time.monotonic() // CACHE_SECONDS)).get(name, default)
