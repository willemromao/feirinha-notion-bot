#!/usr/bin/env python3
"""Consulta, configura ou remove o webhook do Telegram de um ambiente."""
import argparse
import sys
from pathlib import Path
from urllib.parse import urlsplit

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts._telegram_api import telegram_request
from src.runtime_secrets import SecretConfigurationError, read_settings


def https_url(value: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise argparse.ArgumentTypeError("informe uma URL HTTPS sem credenciais")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("environment", choices=("dev", "prod"))
    operations = parser.add_subparsers(dest="operation", required=True)
    operations.add_parser("status")
    operations.add_parser("delete")
    operations.add_parser("set").add_argument("--url", required=True, type=https_url)
    args = parser.parse_args()

    try:
        settings = read_settings(args.environment)
        token = settings["TELEGRAM_BOT_TOKEN"]
        if args.operation == "set":
            telegram_request(token, "setWebhook", {
                "url": args.url,
                "secret_token": settings["TELEGRAM_SECRET_TOKEN"],
            })
        elif args.operation == "delete":
            telegram_request(token, "deleteWebhook")

        info = telegram_request(token, "getWebhookInfo")
        configured = "configurado" if info["url"] else "ausente"
        print(f"{args.environment}: webhook {configured}, updates pendentes: {info['pending_update_count']}.")
    except (SecretConfigurationError, httpx.HTTPError, KeyError, ValueError) as exc:
        print(f"{args.environment}: operação de webhook falhou ({type(exc).__name__}).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
