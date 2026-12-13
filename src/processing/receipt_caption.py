"""Interpreta a forma de pagamento e a data manual da legenda."""
import re
import unicodedata
from datetime import datetime

VALID_PAYMENT_METHODS = [
    "Will", "Espécie", "Pix", "Débito - Inter", "Crédito - Inter",
    "Débito - Nubank", "Crédito - Nubank"
]

PAYMENT_METHOD_ALIASES = {
    "will": "Will",
    "especie": "Espécie",
    "dinheiro": "Espécie",
    "pix": "Pix",
    "debito inter": "Débito - Inter",
    "inter debito": "Débito - Inter",
    "credito inter": "Crédito - Inter",
    "inter credito": "Crédito - Inter",
    "debito nubank": "Débito - Nubank",
    "nubank debito": "Débito - Nubank",
    "credito nubank": "Crédito - Nubank",
    "nubank credito": "Crédito - Nubank",
}


def parse_caption(raw_caption: str) -> tuple[str | None, str | None]:
    """Extrai forma de pagamento e data manual (ISO) de uma legenda do Telegram."""
    lines = [line.strip() for line in str(raw_caption or "").splitlines() if line.strip()]
    if not lines:
        return None, None

    payment_method = normalize_payment_method(lines[0])
    manual_date_iso = None
    if len(lines) > 1:
        manual_date_iso = parse_manual_date_to_iso(lines[1])

    return payment_method, manual_date_iso

def parse_manual_date_to_iso(date_str: str) -> str | None:
    """Converte data manual DD/MM/AA ou DD/MM/AAAA para YYYY-MM-DD."""
    text = str(date_str or "").strip()
    match = re.fullmatch(r"(\d{2})/(\d{2})/(\d{2}|\d{4})", text)
    if not match:
        return None

    day, month, year = match.groups()
    year_int = int(year)
    if len(year) == 2:
        year_int = 2000 + year_int

    try:
        parsed = datetime(year_int, int(month), int(day))
    except ValueError:
        return None

    return parsed.strftime("%Y-%m-%d")

def normalize_payment_method(raw_payment_method: str) -> str | None:
    """Normaliza texto livre para uma forma de pagamento válida."""
    normalized = _normalize_free_text(raw_payment_method)
    if not normalized:
        return None

    if normalized in PAYMENT_METHOD_ALIASES:
        return PAYMENT_METHOD_ALIASES[normalized]

    for alias, payment_method in PAYMENT_METHOD_ALIASES.items():
        if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", normalized):
            return payment_method

    return None

def list_payment_methods() -> list[str]:
    """Retorna os valores oficiais aceitos pelo Notion."""
    return VALID_PAYMENT_METHODS.copy()

def _normalize_free_text(value: str) -> str:
    """Remove acentos e pontuação para matching tolerante."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"[^a-zA-Z0-9]+", " ", text).strip().lower()
    return re.sub(r"\s+", " ", text)
