"""Read-only authenticated Lambda invocation used by the deployment pipeline."""
import os
from typing import Any

from src.runtime_secrets import load_runtime_settings

PROBE_EVENT = {"feirinha_release_probe": 1}
QUEUE_CONTRACT = 1
CHECKPOINT_CONTRACT = 1


def probe(kind: str, context: Any) -> dict[str, Any]:
    """Check dependencies from inside the published version without writes."""
    settings = load_runtime_settings()
    if kind == "worker":
        from src.notion.client import NotionClient

        try:
            NotionClient(settings["NOTION_DATABASE_ID"].strip(), settings["NOTION_TOKEN"].strip())
        except Exception:
            raise RuntimeError("Worker Notion schema probe failed") from None
        os.environ["DYNAMODB_TABLE_NAME"]
        os.environ["RECEIPT_QUEUE_ARN"]
    else:
        os.environ["RECEIPT_QUEUE_URL"]

    return {
        "ok": True,
        "kind": kind,
        "environment": os.environ["APP_ENV"],
        "version": context.function_version,
        "queue_contract": QUEUE_CONTRACT,
        "checkpoint_contract": CHECKPOINT_CONTRACT,
    }
