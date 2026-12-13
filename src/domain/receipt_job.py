"""Contrato versionado da fila de recibos."""
import json
from dataclasses import asdict, dataclass
from datetime import date
from hashlib import sha256

from src.processing.receipt_caption import VALID_PAYMENT_METHODS

JOB_MAX_AGE = 14 * 24 * 60 * 60


@dataclass(frozen=True)
class ReceiptJob:
    update_id: int
    user_id: int
    chat_id: int
    message_id: int
    message_date: int
    file_id: str
    payment_method: str
    manual_date: str | None

    def encode(self) -> str:
        return json.dumps({"version": 1, **asdict(self)}, separators=(",", ":"), sort_keys=True)

    def fingerprint(self) -> str:
        return sha256(self.encode().encode()).hexdigest()

    @classmethod
    def decode(cls, body: str) -> "ReceiptJob":
        data = json.loads(body)
        if not isinstance(data, dict) or type(data.get("version")) is not int or data.pop("version") != 1:
            raise ValueError("Unsupported receipt job")
        job = cls(**data)
        for value in (job.update_id, job.user_id, job.message_id, job.message_date):
            if type(value) is not int or value <= 0:
                raise ValueError("Invalid receipt job identifier")
        if type(job.chat_id) is not int or not job.chat_id:
            raise ValueError("Invalid receipt job chat")
        if not isinstance(job.file_id, str) or not job.file_id.strip() or len(job.file_id) > 1024:
            raise ValueError("Invalid receipt job file")
        if job.payment_method not in VALID_PAYMENT_METHODS:
            raise ValueError("Invalid payment method")
        if job.manual_date is not None:
            if date.fromisoformat(job.manual_date).isoformat() != job.manual_date:
                raise ValueError("Invalid manual date")
        return job
