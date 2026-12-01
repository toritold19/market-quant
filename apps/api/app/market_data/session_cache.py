"""Short shared cache for the session candle read.

Candle history fetches the exchange on every call. The session route polls
that read, so this cache lets concurrent clients reuse one recent response.
It is process memory only: entries expire, the map has a fixed size, and a
later request after the TTL fetches again. A failed fetch is not stored.
"""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from app.domain.models import Candle

SessionKey = tuple[str, int, str]


class CandleReader(Protocol):
    async def get_candles(
        self,
        exchange: str,
        market_id: int,
        resolution: str,
        limit: int,
    ) -> Sequence[Candle]: ...


@dataclass(frozen=True)
class _Entry:
    stored_at: float
    limit: int
    candles: tuple[Candle, ...]


class SessionCandleCache:
    def __init__(self, *, ttl_seconds: float = 20.0, max_entries: int = 32) -> None:
        if ttl_seconds <= 0:
            raise ValueError("Session cache TTL must be positive")
        if max_entries < 1:
            raise ValueError("Session cache must keep at least one entry")
        self._ttl = ttl_seconds
        self._max_entries = max_entries
        self._entries: OrderedDict[SessionKey, _Entry] = OrderedDict()
        self._inflight: dict[SessionKey, asyncio.Task[list[Candle]]] = {}
        self._lock = asyncio.Lock()

    async def get(
        self,
        history: CandleReader,
        exchange: str,
        market_id: int,
        resolution: str,
        limit: int,
    ) -> list[Candle]:
        key = (exchange, market_id, resolution)
        async with self._lock:
            cached = self._fresh(key, limit)
            if cached is not None:
                return cached
            task = self._inflight.get(key)
            if task is None:
                task = asyncio.create_task(
                    self._load(history, key, exchange, market_id, resolution, limit)
                )
                self._inflight[key] = task
        try:
            return await task
        finally:
            async with self._lock:
                if self._inflight.get(key) is task:
                    del self._inflight[key]

    def _fresh(self, key: SessionKey, limit: int) -> list[Candle] | None:
        entry = self._entries.get(key)
        if entry is None or entry.limit != limit:
            return None
        if time.monotonic() - entry.stored_at >= self._ttl:
            return None
        self._entries.move_to_end(key)
        return list(entry.candles)

    async def _load(
        self,
        history: CandleReader,
        key: SessionKey,
        exchange: str,
        market_id: int,
        resolution: str,
        limit: int,
    ) -> list[Candle]:
        candles = await history.get_candles(exchange, market_id, resolution, limit)
        stored = tuple(candles)
        async with self._lock:
            self._entries[key] = _Entry(time.monotonic(), limit, stored)
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)
        return list(stored)
