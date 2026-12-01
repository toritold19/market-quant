"""The session candle cache is shared, bounded, and safe to refresh."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal

from app.domain.models import Candle
from app.market_data.session_cache import SessionCandleCache


def _candle(market_id: int, mark: int) -> Candle:
    return Candle(
        exchange="lighter",
        market_id=market_id,
        resolution="15m",
        open_time=datetime(2026, 1, 15, tzinfo=UTC),
        open_time_ms=mark,
        open=Decimal("1"),
        high=Decimal("1"),
        low=Decimal("1"),
        close=Decimal("1"),
        base_volume=Decimal("1"),
        quote_volume=Decimal("0"),
        last_trade_id=mark,
    )


class _History:
    def __init__(self, *, delay: float = 0.0, fail: bool = False) -> None:
        self.calls = 0
        self.delay = delay
        self.fail = fail

    async def get_candles(
        self,
        exchange: str,
        market_id: int,
        resolution: str,
        limit: int,
    ) -> list[Candle]:
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise RuntimeError(f"upstream {exchange} {resolution} {limit}")
        return [_candle(market_id, self.calls)]


async def test_clients_share_one_fresh_read() -> None:
    history = _History(delay=0.05)
    cache = SessionCandleCache(ttl_seconds=30, max_entries=4)
    first, second = await asyncio.gather(
        cache.get(history, "lighter", 7, "15m", 500),
        cache.get(history, "lighter", 7, "15m", 500),
    )
    assert history.calls == 1
    assert first == second
    assert first[0].market_id == 7


async def test_a_later_request_fetches_again_after_the_ttl() -> None:
    history = _History()
    cache = SessionCandleCache(ttl_seconds=0.02, max_entries=4)
    await cache.get(history, "lighter", 7, "15m", 500)
    await asyncio.sleep(0.03)
    await cache.get(history, "lighter", 7, "15m", 500)
    assert history.calls == 2


async def test_markets_do_not_share_a_cache_entry() -> None:
    history = _History()
    cache = SessionCandleCache(ttl_seconds=30, max_entries=4)
    first = await cache.get(history, "lighter", 7, "15m", 500)
    second = await cache.get(history, "lighter", 8, "15m", 500)
    assert history.calls == 2
    assert first[0].market_id == 7
    assert second[0].market_id == 8


async def test_the_cache_drops_the_oldest_entry() -> None:
    history = _History()
    cache = SessionCandleCache(ttl_seconds=30, max_entries=2)
    await cache.get(history, "lighter", 1, "15m", 500)
    await cache.get(history, "lighter", 2, "15m", 500)
    await cache.get(history, "lighter", 3, "15m", 500)
    await cache.get(history, "lighter", 1, "15m", 500)
    assert history.calls == 4


async def test_a_failed_fetch_is_not_cached() -> None:
    history = _History(fail=True)
    cache = SessionCandleCache(ttl_seconds=30, max_entries=4)
    for _ in range(2):
        try:
            await cache.get(history, "lighter", 7, "15m", 500)
        except RuntimeError:
            continue
        raise AssertionError("the failed fetch should surface")
    assert history.calls == 2
