"""Cached instrument catalog."""

from __future__ import annotations

import asyncio
import logging
import time

from app.core.errors import AppError
from app.domain.models import Instrument
from app.providers.base import MarketDataProvider

logger = logging.getLogger(__name__)


def filter_instruments(
    instruments: list[Instrument],
    *,
    status: str | None,
    include_hidden: bool,
) -> list[Instrument]:
    selected = [
        instrument
        for instrument in instruments
        if (include_hidden or not instrument.hidden)
        and (status is None or instrument.status == status)
    ]
    selected.sort(key=lambda instrument: (instrument.symbol, instrument.market_id))
    return selected


class InstrumentCatalog:
    """Caches instruments keyed by ``(exchange, market_id)``.

    Market ids are only unique inside one exchange. A later record with the
    same key replaces the earlier one. Loading still uses the single configured
    provider; the key leaves room for another provider's rows without a collision.
    """

    def __init__(self, provider: MarketDataProvider, ttl_seconds: int) -> None:
        self._provider = provider
        self._ttl_seconds = ttl_seconds
        self._items: list[Instrument] | None = None
        self._loaded_at = 0.0
        self._lock = asyncio.Lock()
        self.last_error: str | None = None

    @property
    def loaded(self) -> bool:
        return self._items is not None

    async def list_instruments(
        self,
        *,
        exchange: str | None = None,
        status: str | None = None,
        include_hidden: bool = False,
    ) -> list[Instrument]:
        items = await self._load()
        if exchange is not None:
            items = [item for item in items if item.exchange == exchange]
        return filter_instruments(items, status=status, include_hidden=include_hidden)

    async def get(self, exchange: str, market_id: int) -> Instrument | None:
        items = await self._load()
        found = _find(items, exchange, market_id)
        if found is not None:
            return found
        items = await self._load(force=True)
        return _find(items, exchange, market_id)

    async def _load(self, *, force: bool = False) -> list[Instrument]:
        async with self._lock:
            fresh = (
                self._items is not None
                and not force
                and (time.monotonic() - self._loaded_at) < self._ttl_seconds
            )
            if fresh and self._items is not None:
                return list(self._items)
            try:
                items = await self._provider.list_instruments()
            except AppError as exc:
                self.last_error = exc.message
                if self._items is not None:
                    logger.warning(
                        "Instrument refresh failed; using the cached catalog: %s",
                        exc.message,
                    )
                    return list(self._items)
                raise
            stored = _index(items)
            self._items = stored
            self._loaded_at = time.monotonic()
            self.last_error = None
            logger.info(
                "Discovered %s instruments from %s",
                len(stored),
                self._provider.exchange_id,
            )
            return list(stored)


def _index(items: list[Instrument]) -> list[Instrument]:
    by_key: dict[tuple[str, int], Instrument] = {}
    order: list[tuple[str, int]] = []
    for item in items:
        key = (item.exchange, item.market_id)
        if key in by_key:
            logger.warning(
                "Duplicate instrument %s:%s; keeping the later record",
                item.exchange,
                item.market_id,
            )
        else:
            order.append(key)
        by_key[key] = item
    return [by_key[key] for key in order]


def _find(items: list[Instrument], exchange: str, market_id: int) -> Instrument | None:
    return next(
        (item for item in items if item.exchange == exchange and item.market_id == market_id),
        None,
    )
