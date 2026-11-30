"""Decimal parsing that keeps the exact decimal token from JSON."""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import BeforeValidator, PlainSerializer


def parse_decimal(value: object) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool) or value is None:
        raise ValueError("expected a decimal value")
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        try:
            return Decimal(value)
        except InvalidOperation as exc:
            raise ValueError("invalid decimal") from exc
    if isinstance(value, float):
        return Decimal(str(value))
    raise ValueError("expected a decimal value")


def dump_decimal(value: Decimal) -> str:
    return format(value, "f")


DecimalJson = Annotated[
    Decimal,
    BeforeValidator(parse_decimal),
    PlainSerializer(dump_decimal, return_type=str, when_used="json"),
]


def loads_decimal(data: str | bytes) -> Any:
    text = data.decode() if isinstance(data, bytes) else data
    return json.loads(text, parse_float=Decimal)
