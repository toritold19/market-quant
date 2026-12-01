"""Historical candle requests.

Lighter documents ``start_timestamp`` as an inclusive millisecond timestamp and
caps a response at 500 candles. ``count_back`` is only a sizing hint when the
start is 0; an explicit range takes precedence and is not a strict length.
The end bound is not documented as inclusive or exclusive. This window uses
resolution boundaries so a request for ``limit`` buckets does not span
``limit + 1`` opens, and the bucket that contains the end time stays inside
the range. The returned end is the next boundary, which is the close of that
bucket.
"""

from datetime import UTC, datetime

from app.core.errors import AppError
from app.domain.models import Candle
from app.domain.resolutions import RESOLUTION_MS
from app.instruments.service import InstrumentCatalog
from app.providers.base import MarketDataProvider


def candle_window(resolution: str, limit: int, end_ms: int | None = None) -> tuple[int, int]:
    """Return ``(start_ms, end_ms)`` aligned to ``resolution``.

    ``start_ms`` is inclusive and is the open of the oldest requested bucket.
    ``end_ms`` is the next boundary after the bucket that contains the supplied
    end (or the current time). That bucket is the in-progress candle when the
    end is "now". Both values sit on a timeframe boundary unless the start is
    clamped to 0, which is itself a boundary for every supported resolution.
    """

    if resolution not in RESOLUTION_MS:
        raise AppError(f"Unsupported resolution '{resolution}'", status_code=422)
    if limit < 1:
        raise AppError("Candle limit must be at least 1", status_code=422)
    end = int(datetime.now(tz=UTC).timestamp() * 1000) if end_ms is None else end_ms
    if end < 0:
        raise AppError("Candle end must be at least 0", status_code=422)
    step = RESOLUTION_MS[resolution]
    current_open = (end // step) * step
    start = current_open - step * (limit - 1)
    if start < 0:
        start = 0
    return start, current_open + step


def prepare_candles(
    candles: list[Candle],
    *,
    start_ms: int | None = None,
    end_ms: int | None = None,
    limit: int | None = None,
) -> list[Candle]:
    """Sort by open time and keep one candle per open.

    Opens outside ``[start_ms, end_ms)`` are dropped. Duplicate opens keep the
    candle with the greater ``last_trade_id`` when the ids differ, otherwise
    the later item. Intervals the exchange did not return are left missing.
    A short response is partial history, not a signal to invent candles. When
    more than ``limit`` opens remain, the newest ``limit`` are kept.
    """

    by_open: dict[int, Candle] = {}
    for candle in candles:
        if start_ms is not None and candle.open_time_ms < start_ms:
            continue
        if end_ms is not None and candle.open_time_ms >= end_ms:
            continue
        current = by_open.get(candle.open_time_ms)
        if current is None or _prefer_candle(candle, current):
            by_open[candle.open_time_ms] = candle
    ordered = [by_open[open_time] for open_time in sorted(by_open)]
    if limit is not None and len(ordered) > limit:
        return ordered[-limit:]
    return ordered


def _prefer_candle(candidate: Candle, current: Candle) -> bool:
    candidate_id = candidate.last_trade_id
    current_id = current.last_trade_id
    if candidate_id is not None and current_id is not None and candidate_id != current_id:
        return candidate_id > current_id
    if candidate_id is not None and current_id is None:
        return True
    if candidate_id is None and current_id is not None:
        return False
    return True


class CandleHistory:
    def __init__(self, provider: MarketDataProvider, catalog: InstrumentCatalog) -> None:
        self._provider = provider
        self._catalog = catalog

    async def get_candles(
        self,
        exchange: str,
        market_id: int,
        resolution: str,
        limit: int,
    ) -> list[Candle]:
        instrument = await self._catalog.get(exchange, market_id)
        if instrument is None or instrument.exchange != self._provider.exchange_id:
            raise AppError(f"No instrument with market id {market_id}", status_code=404)
        start_ms, end_ms = candle_window(resolution, limit)
        candles = await self._provider.fetch_candles(
            market_id,
            resolution,
            start_ms,
            end_ms,
            limit,
        )
        return prepare_candles(candles, start_ms=start_ms, end_ms=end_ms, limit=limit)
