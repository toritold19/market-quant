"""Historical candle requests."""

from datetime import UTC, datetime

from app.core.errors import AppError
from app.domain.models import Candle
from app.domain.resolutions import RESOLUTION_MS
from app.instruments.service import InstrumentCatalog
from app.providers.base import MarketDataProvider


def candle_window(resolution: str, limit: int, end_ms: int | None = None) -> tuple[int, int]:
    if resolution not in RESOLUTION_MS:
        raise AppError(f"Unsupported resolution '{resolution}'", status_code=422)
    if limit < 1:
        raise AppError("Candle limit must be at least 1", status_code=422)
    end = int(datetime.now(tz=UTC).timestamp() * 1000) if end_ms is None else end_ms
    start = max(0, end - RESOLUTION_MS[resolution] * limit)
    return start, end


def prepare_candles(candles: list[Candle]) -> list[Candle]:
    by_open: dict[int, Candle] = {}
    for candle in candles:
        by_open[candle.open_time_ms] = candle
    return [by_open[open_time] for open_time in sorted(by_open)]


class CandleHistory:
    def __init__(self, provider: MarketDataProvider, catalog: InstrumentCatalog) -> None:
        self._provider = provider
        self._catalog = catalog

    async def get_candles(self, market_id: int, resolution: str, limit: int) -> list[Candle]:
        instrument = await self._catalog.get(market_id)
        if instrument is None:
            raise AppError(f"No instrument with market id {market_id}", status_code=404)
        start_ms, end_ms = candle_window(resolution, limit)
        candles = await self._provider.fetch_candles(
            market_id,
            resolution,
            start_ms,
            end_ms,
            limit,
        )
        return prepare_candles(candles)
