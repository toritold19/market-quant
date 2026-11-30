"""Candle normalization and history preparation."""

from datetime import UTC, datetime
from decimal import Decimal

from app.core.decimals import loads_decimal
from app.domain.models import Candle, Instrument
from app.instruments.service import InstrumentCatalog
from app.market_data.history import candle_window, prepare_candles
from app.providers.lighter.normalize import candle_from_wire

REST_BODY = """
{
  "code": 200,
  "r": "1m",
  "c": [
    {"t": 1796050320000, "o": 10.5, "h": 11, "l": 10, "c": 10.25, "v": 2, "V": 21.5, "i": 4},
    {"t": 1796050260000, "o": 10, "h": 10.5, "l": 9.5, "c": 10.5, "i": 3},
    {"t": 1796050320000, "o": 10.5, "h": 12, "l": 10, "c": 11, "v": 3, "V": 33, "i": 5,
     "O": 10.5, "H": 12, "L": 10, "C": 11},
    {"t": 1796050380000, "h": 1, "l": 1, "c": 1}
  ]
}
"""


def _candle(open_time_ms: int, close: str) -> Candle:
    parsed = candle_from_wire(
        {"t": open_time_ms, "o": close, "h": close, "l": close, "c": close, "v": "1", "V": "1"},
        exchange="lighter",
        market_id=7,
        resolution="1m",
    )
    assert parsed is not None
    return parsed


def test_rest_candles_normalize_and_keep_decimal_text() -> None:
    payload = loads_decimal(REST_BODY)
    candles = [
        candle
        for item in payload["c"]
        if isinstance(item, dict)
        and (
            candle := candle_from_wire(
                item, exchange="lighter", market_id=7, resolution="1m"
            )
        )
        is not None
    ]
    assert len(candles) == 3
    omitted_volume = candles[1]
    assert omitted_volume.base_volume == Decimal("0")
    assert omitted_volume.quote_volume == Decimal("0")
    prepared = prepare_candles(candles)
    assert [candle.open_time_ms for candle in prepared] == [1796050260000, 1796050320000]
    assert prepared[1].close == Decimal("11")
    assert prepared[1].model_dump(mode="json")["open"] == "10.5"
    assert prepared[1].open_time == datetime.fromtimestamp(1796050320000 / 1000, tz=UTC)
    assert prepared[1].model_dump(mode="json")["open_time"].endswith("Z")


def test_candle_window_uses_resolution_and_clamps_at_zero() -> None:
    start, end = candle_window("1m", 2, end_ms=120_000)
    assert (start, end) == (0, 120_000)
    start, end = candle_window("1h", 3, end_ms=20_000_000)
    assert (start, end) == (20_000_000 - 3 * 60 * 60 * 1000, 20_000_000)


class _FakeProvider:
    exchange_id = "lighter"
    display_name = "Lighter"
    resolutions = ("1m",)

    async def list_instruments(self) -> list[Instrument]:
        return [
            Instrument(
                exchange="lighter",
                symbol="SAMPLE",
                market_id=7,
                kind="perp",
                status="active",
                price_decimals=1,
                size_decimals=2,
                min_base_amount=Decimal("1"),
                min_quote_amount=Decimal("1"),
            )
        ]

    async def fetch_candles(
        self,
        market_id: int,
        resolution: str,
        start_ms: int,
        end_ms: int,
        count_back: int,
    ) -> list[Candle]:
        assert market_id == 7
        assert resolution == "5m"
        assert count_back == 2
        assert end_ms > start_ms
        return [_candle(2_000, "3"), _candle(1_000, "2"), _candle(2_000, "4")]


async def test_history_service_sorts_and_dedupes() -> None:
    from app.market_data.history import CandleHistory

    provider = _FakeProvider()
    catalog = InstrumentCatalog(provider, ttl_seconds=60)
    history = CandleHistory(provider, catalog)
    candles = await history.get_candles(7, "5m", 2)
    assert [candle.close for candle in candles] == [Decimal("2"), Decimal("4")]


async def test_history_unknown_market_is_not_found() -> None:
    from app.core.errors import AppError
    from app.market_data.history import CandleHistory

    provider = _FakeProvider()
    history = CandleHistory(provider, InstrumentCatalog(provider, ttl_seconds=60))
    try:
        await history.get_candles(99, "1m", 10)
    except AppError as exc:
        assert exc.status_code == 404
    else:
        raise AssertionError("expected a missing instrument error")
