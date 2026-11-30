"""Normalized model encoding."""

from decimal import Decimal

from app.core.decimals import loads_decimal
from app.domain.models import Candle, Instrument


def test_decimal_json_keeps_exchange_precision() -> None:
    instrument = Instrument(
        exchange="lighter",
        symbol="SAMPLE",
        market_id=7,
        kind="perp",
        status="active",
        price_decimals=1,
        size_decimals=5,
        min_base_amount=Decimal("0.00070"),
        min_quote_amount=Decimal("10.000000"),
        last_trade_price=Decimal("7338.8"),
    )
    payload = instrument.model_dump(mode="json")
    assert payload["min_base_amount"] == "0.00070"
    assert payload["min_quote_amount"] == "10.000000"
    assert payload["last_trade_price"] == "7338.8"


def test_json_numbers_parse_as_exact_decimals() -> None:
    payload = loads_decimal('{"price": 0.3, "whole": 12}')
    assert payload["price"] == Decimal("0.3")
    assert payload["whole"] == 12


def test_candle_open_time_serializes_as_utc() -> None:
    candle = Candle.model_validate(
        {
            "exchange": "lighter",
            "market_id": 3,
            "resolution": "1m",
            "open_time": "2026-11-30T15:50:00Z",
            "open_time_ms": 1796053800000,
            "open": "10.50",
            "high": "11",
            "low": "10",
            "close": "10.25",
            "base_volume": "1.0",
            "quote_volume": "10",
            "last_trade_id": 9,
        }
    )
    payload = candle.model_dump(mode="json")
    assert payload["open_time"] == "2026-11-30T15:50:00Z"
    assert payload["open"] == "10.50"
    assert payload["close"] == "10.25"
    assert isinstance(candle.open, Decimal)
