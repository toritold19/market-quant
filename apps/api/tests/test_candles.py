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


def _candle(open_time_ms: int, close: str, trade_id: int | None = None) -> Candle:
    payload: dict[str, object] = {
        "t": open_time_ms,
        "o": close,
        "h": close,
        "l": close,
        "c": close,
        "v": "1",
        "V": "1",
    }
    if trade_id is not None:
        payload["i"] = trade_id
    parsed = candle_from_wire(payload, exchange="lighter", market_id=7, resolution="1m")
    assert parsed is not None
    return parsed


def test_prepare_candles_prefers_the_greater_trade_id_and_keeps_gaps() -> None:
    step = 60_000
    prepared = prepare_candles(
        [
            _candle(step * 2, "1", trade_id=5),
            _candle(step * 2, "9", trade_id=4),
            _candle(step * 4, "3", trade_id=1),
        ],
        start_ms=0,
        end_ms=step * 5,
        limit=5,
    )
    assert [candle.open_time_ms for candle in prepared] == [step * 2, step * 4]
    assert prepared[0].close == Decimal("1")


def test_prepare_candles_keeps_the_newest_when_the_window_is_over_filled() -> None:
    prepared = prepare_candles(
        [_candle(index * 60_000, str(index)) for index in range(6)],
        start_ms=0,
        end_ms=6 * 60_000,
        limit=4,
    )
    assert [candle.open_time_ms for candle in prepared] == [
        2 * 60_000,
        3 * 60_000,
        4 * 60_000,
        5 * 60_000,
    ]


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


def test_candle_window_aligns_to_the_bucket_that_contains_the_end() -> None:
    # 150_000 sits in the 1m bucket that opens at 120_000. Two buckets end at the next boundary.
    start, end = candle_window("1m", 2, end_ms=150_000)
    assert (start, end) == (60_000, 180_000)
    assert start <= 120_000 < end
    assert not (start <= 180_000 < end)

    # An exact boundary is the open of the in-progress candle, not the close of the previous one.
    start, end = candle_window("1m", 2, end_ms=120_000)
    assert (start, end) == (60_000, 180_000)

    start, end = candle_window("1h", 3, end_ms=20_000_000)
    assert (start, end) == (10_800_000, 21_600_000)
    assert start % (60 * 60 * 1000) == 0
    assert end % (60 * 60 * 1000) == 0


def test_candle_window_clamps_at_zero_without_padding() -> None:
    start, end = candle_window("1m", 5, end_ms=30_000)
    assert (start, end) == (0, 60_000)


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

    def __init__(self) -> None:
        self.calls: list[tuple[int, int, int, str]] = []

    async def fetch_candles(
        self,
        market_id: int,
        resolution: str,
        start_ms: int,
        end_ms: int,
        count_back: int,
    ) -> list[Candle]:
        self.calls.append((market_id, start_ms, end_ms, resolution))
        step = end_ms - start_ms
        older = start_ms
        current = end_ms - (step // count_back if count_back else step)
        return [
            _candle(current, "1", trade_id=2),
            _candle(older, "2", trade_id=1),
            _candle(current, "4", trade_id=9),
            _candle(start_ms - 60_000, "9", trade_id=1),
            _candle(end_ms, "8", trade_id=1),
        ]


async def test_history_service_sorts_dedupes_and_drops_outside_the_window() -> None:
    from app.market_data.history import CandleHistory

    provider = _FakeProvider()
    catalog = InstrumentCatalog(provider, ttl_seconds=60)
    history = CandleHistory(provider, catalog)
    candles = await history.get_candles("lighter", 7, "5m", 2)
    assert provider.calls[0][0] == 7
    start_ms, end_ms = provider.calls[0][1], provider.calls[0][2]
    assert start_ms % (5 * 60_000) == 0
    assert end_ms % (5 * 60_000) == 0
    assert end_ms - start_ms == 2 * 5 * 60_000
    assert [candle.close for candle in candles] == [Decimal("2"), Decimal("4")]
    assert all(start_ms <= candle.open_time_ms < end_ms for candle in candles)


async def test_history_keeps_a_short_response_and_does_not_fill_gaps() -> None:
    from app.market_data.history import CandleHistory

    class ShortProvider(_FakeProvider):
        async def fetch_candles(
            self,
            market_id: int,
            resolution: str,
            start_ms: int,
            end_ms: int,
            count_back: int,
        ) -> list[Candle]:
            self.calls.append((market_id, start_ms, end_ms, resolution))
            assert count_back == 4
            return [_candle(start_ms, "1"), _candle(end_ms - 60_000, "3")]

    provider = ShortProvider()
    history = CandleHistory(provider, InstrumentCatalog(provider, ttl_seconds=60))
    candles = await history.get_candles("lighter", 7, "1m", 4)
    assert [candle.open_time_ms for candle in candles] == [
        provider.calls[0][1],
        provider.calls[0][2] - 60_000,
    ]
    assert len(candles) == 2


async def test_history_unknown_market_or_exchange_is_not_found() -> None:
    from app.core.errors import AppError
    from app.market_data.history import CandleHistory

    provider = _FakeProvider()
    history = CandleHistory(provider, InstrumentCatalog(provider, ttl_seconds=60))
    for exchange, market_id in (("lighter", 99), ("other", 7)):
        try:
            await history.get_candles(exchange, market_id, "1m", 10)
        except AppError as exc:
            assert exc.status_code == 404
        else:
            raise AssertionError(f"expected a missing instrument error for {exchange}:{market_id}")
    assert provider.calls == []
