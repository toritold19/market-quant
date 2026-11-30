"""Instrument cache identity."""

from decimal import Decimal

from app.domain.models import Instrument
from app.instruments.service import InstrumentCatalog


def _instrument(exchange: str, market_id: int, symbol: str) -> Instrument:
    return Instrument(
        exchange=exchange,
        symbol=symbol,
        market_id=market_id,
        kind="perp",
        status="active",
        price_decimals=1,
        size_decimals=1,
        min_base_amount=Decimal("1"),
        min_quote_amount=Decimal("1"),
    )


class _Provider:
    exchange_id = "lighter"
    display_name = "Lighter"
    resolutions = ("1m",)

    async def list_instruments(self) -> list[Instrument]:
        return [
            _instrument("lighter", 7, "FIRST"),
            _instrument("other", 7, "OTHER"),
            _instrument("lighter", 7, "SECOND"),
        ]

    async def fetch_candles(
        self,
        market_id: int,
        resolution: str,
        start_ms: int,
        end_ms: int,
        count_back: int,
    ) -> list[object]:
        del market_id, resolution, start_ms, end_ms, count_back
        raise AssertionError("candle history is not part of this test")


async def test_catalog_keys_do_not_collide_across_exchanges() -> None:
    catalog = InstrumentCatalog(_Provider(), ttl_seconds=60)
    lighter = await catalog.get("lighter", 7)
    other = await catalog.get("other", 7)
    assert lighter is not None and lighter.symbol == "SECOND"
    assert other is not None and other.symbol == "OTHER"
    listed = await catalog.list_instruments(exchange="lighter")
    assert [item.symbol for item in listed] == ["SECOND"]
