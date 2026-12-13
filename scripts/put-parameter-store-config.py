#!/usr/bin/env python3
"""Write a validated configuration to one environment's SecureString parameter."""
import argparse
import getpass
import json
import sys
import warnings
from pathlib import Path

import boto3
import httpx
from botocore.exceptions import BotoCoreError, ClientError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from runtime_secrets import SecretConfigurationError, parameter_name, read_settings, validate_settings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("environment", choices=("dev", "prod"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--overwrite", action="store_true", help="Replace the existing configuration")
    mode.add_argument("--replace-telegram-token", action="store_true", help="Replace only the Telegram bot token")
    args = parser.parse_args()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            if args.replace_telegram_token:
                settings = read_settings(args.environment)
                token = getpass.getpass("Novo token do Telegram (entrada oculta): ").strip()
                response = httpx.get(f"https://api.telegram.org/bot{token}/getMe", timeout=15)
                response.raise_for_status()
                if response.json().get("ok") is not True:
                    raise SecretConfigurationError("Telegram rejected the replacement token")
                settings["TELEGRAM_BOT_TOKEN"] = token
            else:
                raw = getpass.getpass("Configuração JSON em uma linha (entrada oculta): ")
                settings = json.loads(raw)
        value = json.dumps(validate_settings(settings), separators=(",", ":"))
        if len(value.encode()) > 4096:
            raise SecretConfigurationError("The configuration exceeds the Standard tier limit")
        result = boto3.client("ssm").put_parameter(
            Name=parameter_name(args.environment),
            Value=value,
            Type="SecureString",
            Tier="Standard",
            KeyId=f"alias/feirinha-notion-bot-{args.environment}-ssm",
            Overwrite=args.overwrite or args.replace_telegram_token,
        )
    except (
        BotoCoreError, ClientError, httpx.HTTPError, ValueError,
        SecretConfigurationError, getpass.GetPassWarning, EOFError,
    ) as exc:
        print(f"{args.environment}: configuração não gravada ({type(exc).__name__}).", file=sys.stderr)
        return 1
    print(f"{args.environment}: configuração gravada na versão {result['Version']}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
