"""Provider contract used by market discovery and candle history."""

from typing import Protocol

from app.domain.models import Candle, Instrument


class MarketDataProvider(Protocol):
    exchange_id: str
    display_name: str
    resolutions: tuple[str, ...]

    async def list_instruments(self) -> list[Instrument]:
        """Return every instrument the provider currently exposes."""

    async def fetch_candles(
        self,
        market_id: int,
        resolution: str,
        start_ms: int,
        end_ms: int,
        count_back: int,
    ) -> list[Candle]:
        """Return trade candles in the requested window. Order is not guaranteed."""
