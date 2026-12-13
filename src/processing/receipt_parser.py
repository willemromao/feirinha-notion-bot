"""
Parser para processar e validar dados extraídos de comprovantes
"""
import json
import logging
import re
import unicodedata
from typing import Any

from src.domain.product import VALID_CATEGORIES, ValidatedProduct
from src.processing.receipt_caption import (
    list_payment_methods,
    normalize_payment_method,
    parse_caption,
    parse_manual_date_to_iso,
)

logger = logging.getLogger(__name__)

UNIT_ALIASES = {
    "kg": "kg",
    "quilo": "kg",
    "quilograma": "kg",
    "g": "g",
    "gr": "g",
    "grama": "g",
    "gramas": "g",
    "ml": "ml",
    "l": "l",
    "lt": "l",
    "lts": "l",
    "un": "un",
    "und": "un",
    "unid": "un",
    "unidade": "un",
}

PACKAGE_ALIASES = {
    "pc": "Pacote",
    "pct": "Pacote",
    "pcte": "Pacote",
    "pacote": "Pacote",
    "cx": "Caixa",
    "caixa": "Caixa",
    "fr": "Frasco",
    "frasco": "Frasco",
    "gar": "Garrafa",
    "garrafa": "Garrafa",
    "lt": "Lata",
    "lata": "Lata",
    "pote": "Pote",
    "sache": "Sachê",
    "sachê": "Sachê",
}


def _strip_json_fences(response: str) -> str:
    return response.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()


def looks_like_truncated_json(response: str) -> bool:
    """Identifica um array JSON provavelmente truncado."""
    text = _strip_json_fences(response)
    return text.startswith("[") and (
        text.count("[") > text.count("]") or text.count("{") > text.count("}")
    )


def _format_decimal(value: float) -> str:
    """Formata número de forma legível para textos (ex.: 1,5)."""
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return text.replace(".", ",")


class ReceiptParser:
    """Parser para validar e estruturar dados de comprovantes"""

    parse_caption = staticmethod(parse_caption)
    parse_manual_date_to_iso = staticmethod(parse_manual_date_to_iso)
    normalize_payment_method = staticmethod(normalize_payment_method)
    list_payment_methods = staticmethod(list_payment_methods)

    @staticmethod
    def parse_openai_response(
        response: str,
        payment_method: str,
        override_date: str | None = None,
    ) -> list[ValidatedProduct] | None:
        """
        Faz parse da resposta JSON da OpenAI e valida os dados

        Args:
            response: String JSON retornada pela OpenAI
            payment_method: Forma de pagamento já validada externamente

        Returns:
            Lista de produtos validados ou None em caso de erro
        """
        try:
            normalized_payment_method = ReceiptParser.normalize_payment_method(payment_method)
            if not normalized_payment_method:
                logger.error("Forma de pagamento inválida para o parse")
                return None

            products = json.loads(_strip_json_fences(response))

            if not isinstance(products, list):
                logger.error("Resposta da OpenAI não é um array")
                return None

            logger.info(f"OpenAI retornou {len(products)} item(ns) brutos")

            validated_products: list[ValidatedProduct] = []
            for idx, product in enumerate(products):
                validated = ReceiptParser._validate_product(
                    product,
                    idx,
                    normalized_payment_method,
                    override_date,
                )
                if validated:
                    validated_products.append(validated)

            if not validated_products:
                logger.error("Nenhum produto válido encontrado")
                return None

            logger.info(f"{len(validated_products)} produtos validados com sucesso")
            return validated_products

        except json.JSONDecodeError as e:
            logger.error("JSON inválido na resposta da OpenAI (linha %d, coluna %d)", e.lineno, e.colno)
            return None
        except Exception as e:
            logger.error("Erro inesperado ao processar resposta (%s)", type(e).__name__)
            return None

    @staticmethod
    def is_valid_emoji(value: str) -> bool:
        """Aceita um único emoji simples para usar como ícone no Notion."""
        if not isinstance(value, str):
            return False

        cleaned = value.strip()
        if not cleaned:
            return False

        if len(cleaned) > 4:
            return False

        return any(
            ord(char) >= 0x2600 or unicodedata.category(char) == "So"
            for char in cleaned
        )

    @staticmethod
    def _extract_measure_from_product(product_name: str) -> tuple[str, dict[str, Any] | None]:
        """
        Extrai indicador de embalagem/medida no final do nome do produto.

        Exemplos reconhecidos:
        - "... Pc 480G"
        - "... 125 ml"
        - "... 2L"
        """
        if not product_name:
            return product_name, None

        pattern = re.compile(
            r"^(?P<name>.+?)\s+(?:(?P<pkg>pc|pct|pcte|pacote|cx|caixa|fr|frasco|gar|garrafa|lt|lata|pote|sache|sachê)\s+)?(?P<amount>\d+(?:[\.,]\d+)?)\s*(?P<unit>kg|g|gr|grama|gramas|ml|l|lt|lts|un|und|unid|unidade)$",
            re.IGNORECASE,
        )
        match = pattern.match(product_name.strip().rstrip("."))
        if not match:
            return product_name, None

        name = match.group("name").strip()
        pkg_raw = (match.group("pkg") or "").lower()
        amount_raw = match.group("amount").replace(",", ".")
        unit_raw = match.group("unit").lower()

        try:
            amount = float(amount_raw)
        except ValueError:
            return product_name, None

        unit = UNIT_ALIASES.get(unit_raw, unit_raw)
        package = PACKAGE_ALIASES.get(pkg_raw) if pkg_raw else None

        return name, {
            "package": package,
            "amount": amount,
            "unit": unit,
        }

    @staticmethod
    def _normalize_type(tipo: str, qnt: float, extracted_measure: dict[str, Any] | None) -> str:
        """Padroniza campo Tipo para manter consistência no Notion."""
        cleaned_tipo = re.sub(r"\s+", " ", str(tipo or "")).strip()

        if extracted_measure:
            package = extracted_measure["package"]
            amount = _format_decimal(extracted_measure["amount"])
            unit = extracted_measure["unit"]
            if package:
                return f"{package} de {amount} {unit}"
            return f"No peso - {amount} {unit}"

        unit_only = UNIT_ALIASES.get(cleaned_tipo.lower()) if cleaned_tipo else None
        if unit_only:
            if unit_only in {"kg", "g"}:
                if unit_only == "kg" and qnt > 0:
                    amount_in_g = qnt * 1000
                    return f"No peso - {_format_decimal(amount_in_g)} g"
                if unit_only == "g" and qnt > 0:
                    return f"No peso - {_format_decimal(qnt)} g"
                return f"No peso - 1 {unit_only}"
            if qnt > 0:
                return f"{_format_decimal(qnt)} {unit_only}"
            return f"1 {unit_only}"

        return cleaned_tipo

    @staticmethod
    def _clean_product_name(product_name: str) -> str:
        """Remove resíduos de unidade/embalagem ao final do nome do produto."""
        cleaned_name = re.sub(r"\s+", " ", str(product_name or "")).strip().strip(".")
        if not cleaned_name:
            return cleaned_name

        suffix_pattern = re.compile(
            r"\s+(kg|g|gr|ml|l|lt|un|und|unid|unidade|pc|pct|pcte)$",
            re.IGNORECASE,
        )
        while True:
            updated = suffix_pattern.sub("", cleaned_name).strip().strip(".")
            if updated == cleaned_name:
                break
            cleaned_name = updated

        return cleaned_name

    @staticmethod
    def _normalize_product_name(product_name: str) -> str:
        """
        Normaliza texto do produto:
        - remove espaços duplicados
        - se vier em caixa alta, converte para um title case legível
        """
        cleaned = re.sub(r"\s+", " ", str(product_name)).strip()
        if not cleaned:
            return cleaned

        letters = [c for c in cleaned if c.isalpha()]
        if letters:
            upper_ratio = sum(1 for c in letters if c.isupper()) / len(letters)
            if upper_ratio > 0.85:
                cleaned = cleaned.lower().title()

                for word in [" De ", " Da ", " Do ", " Das ", " Dos ", " E "]:
                    cleaned = cleaned.replace(word, word.lower())

        return cleaned

    @staticmethod
    def _validate_product(
        product: dict[str, Any],
        index: int,
        payment_method: str,
        override_date: str | None = None,
    ) -> ValidatedProduct | None:
        """
        Valida campos individuais de um produto

        Args:
            product: Dicionário com dados do produto
            index: Índice do produto na lista

        Returns:
            Produto validado ou None se inválido
        """
        try:
            required_fields = ["Data", "Produto", "Qnt", "Valor", "Categoria"]
            for field in required_fields:
                if field not in product:
                    logger.warning(f"Produto {index}: campo '{field}' ausente")
                    return None

            categoria = product["Categoria"]
            if categoria not in VALID_CATEGORIES:
                logger.warning("Produto %d: categoria inválida", index)
                categoria = "Extra"

            qnt = float(product["Qnt"])
            valor = float(product["Valor"])
            desconto = float(product.get("Desconto", 0))

            product_name = re.sub(r"\s+", " ", str(product["Produto"])).strip()
            product_name, extracted_measure = ReceiptParser._extract_measure_from_product(product_name)
            product_name = ReceiptParser._clean_product_name(product_name)
            product_name = ReceiptParser._normalize_product_name(product_name)
            normalized_type = ReceiptParser._normalize_type(product.get("Tipo", ""), qnt, extracted_measure)

            emoji = str(product.get("Emoji", "")).strip()
            validated_emoji = emoji if ReceiptParser.is_valid_emoji(emoji) else None
            product_date = override_date or str(product["Data"]).strip()
            if not product_date:
                logger.warning(f"Produto {index}: campo 'Data' vazio")
                return None

            return ValidatedProduct(
                data=product_date,
                produto=product_name,
                tipo=normalized_type,
                qnt=qnt,
                valor=valor,
                desconto=desconto,
                categoria=categoria,
                forma_de_pagamento=payment_method,
                emoji=validated_emoji,
            )

        except (ValueError, TypeError) as e:
            logger.warning("Produto %d: erro de validação (%s)", index, type(e).__name__)
            return None
