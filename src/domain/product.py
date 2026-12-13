"""Tipos estruturados para produtos validados."""
from dataclasses import dataclass


VALID_CATEGORIES = (
    "Extra", "Básico", "Óleos/condimentos", "Padaria", "Bebidas",
    "Carnes/ovos", "Frios", "Lanches/besteiras", "Temperos",
    "Grãos/mel", "Frutas", "Legumes/verduras", "Limpeza", "Higiene"
)


@dataclass(frozen=True)
class ValidatedProduct:
    """Representa um produto já validado e normalizado."""

    data: str
    produto: str
    tipo: str
    qnt: float
    valor: float
    desconto: float
    categoria: str
    forma_de_pagamento: str
    emoji: str | None = None
