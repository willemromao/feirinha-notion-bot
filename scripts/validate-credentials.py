#!/usr/bin/env python3
"""Check a single environment's Parameter Store configuration."""
import argparse
import sys
from pathlib import Path

import httpx
from notion_client import Client

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts._telegram_api import telegram_request
from src.notion.schema import validate_database_schema
from src.runtime_secrets import SecretConfigurationError, read_settings


def validate_telegram(settings: dict[str, str]) -> None:
    telegram_request(settings["TELEGRAM_BOT_TOKEN"], "getMe")


def validate_openai(settings: dict[str, str]) -> None:
    response = httpx.get(
        "https://api.openai.com/v1/models",
        headers={"Authorization": f"Bearer {settings['OPENAI_API_KEY']}"},
        timeout=15,
    )
    response.raise_for_status()


def validate_notion(settings: dict[str, str], *, require_processing_id: bool = False) -> None:
    with Client(auth=settings["NOTION_TOKEN"].strip()) as client:
        database = client.databases.retrieve(settings["NOTION_DATABASE_ID"].strip())
    validate_database_schema(database["properties"], require_processing_id=require_processing_id)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("environment", choices=("dev", "prod"))
    parser.add_argument("--worker", action="store_true", help="Exigir a propriedade ID de Processamento")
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
        ("Notion", lambda values: validate_notion(values, require_processing_id=args.worker)),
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
