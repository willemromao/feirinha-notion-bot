#!/usr/bin/env python3
"""Check a single environment's Parameter Store configuration."""
import argparse
import sys
from pathlib import Path

import httpx
from notion_client import Client

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from notion.schema import validate_database_schema
from runtime_secrets import SecretConfigurationError, read_settings


def validate_telegram(settings: dict[str, str]) -> None:
    token = settings["TELEGRAM_BOT_TOKEN"]
    response = httpx.get(f"https://api.telegram.org/bot{token}/getMe", timeout=15)
    response.raise_for_status()
    if response.json().get("ok") is not True:
        raise ValueError("Telegram rejected the credentials")


def validate_openai(settings: dict[str, str]) -> None:
    response = httpx.get(
        "https://api.openai.com/v1/models",
        headers={"Authorization": f"Bearer {settings['OPENAI_API_KEY']}"},
        timeout=15,
    )
    response.raise_for_status()


def validate_notion(settings: dict[str, str]) -> None:
    client = Client(auth=settings["NOTION_TOKEN"])
    database = client.databases.retrieve(settings["NOTION_DATABASE_ID"])
    validate_database_schema(database["properties"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("environment", choices=("dev", "prod"))
    args = parser.parse_args()

    try:
        settings = read_settings(args.environment)
    except SecretConfigurationError:
        print(f"{args.environment}: falha ao ler ou validar o Parameter Store.", file=sys.stderr)
        return 1

    failed = False
    for name, check in (
        ("Telegram", validate_telegram),
        ("OpenAI", validate_openai),
        ("Notion", validate_notion),
    ):
        try:
            check(settings)
            print(f"{args.environment}: {name} OK")
        except httpx.HTTPStatusError as exc:
            print(f"{args.environment}: {name} retornou HTTP {exc.response.status_code}.", file=sys.stderr)
            failed = True
        except Exception as exc:
            print(f"{args.environment}: falha em {name} ({type(exc).__name__}).", file=sys.stderr)
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
