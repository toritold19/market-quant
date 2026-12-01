"""In-memory order book for one instrument.

The engine applies normalized snapshots and level updates. It does not know
which exchange produced them. A book is published as live only while every
accepted update still chains from the last snapshot nonce.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.core.decimals import DecimalJson


class BookStatus(StrEnum):
    SYNCING = "syncing"
    LIVE = "live"
    INVALID = "invalid"
    RESYNCING = "resyncing"
    DISCONNECTED = "disconnected"


class BookLevel(BaseModel):
    model_config = ConfigDict(frozen=True)

    price: Decimal
    size: Decimal


class IncomingOrderBook(BaseModel):
    """One snapshot or incremental update after exchange parsing.

    ``problem`` is set when the payload cannot be applied. ``nonce`` and
    ``begin_nonce`` are the continuity fields when the venue provides them.
    """

    model_config = ConfigDict(frozen=True)

    nonce: int | None = None
    begin_nonce: int | None = None
    code: int | None = None
    bids: tuple[BookLevel, ...] = ()
    asks: tuple[BookLevel, ...] = ()
    problem: str | None = None


class OrderBookLevel(BaseModel):
    model_config = ConfigDict(frozen=True)

    price: DecimalJson
    size: DecimalJson
    cumulative: DecimalJson


class OrderBookView(BaseModel):
    """Book state safe to show. Levels are present only while status is live."""

    model_config = ConfigDict(frozen=True)

    exchange: str
    market_id: int
    status: Literal["syncing", "live", "invalid", "resyncing", "disconnected"]
    nonce: int | None = None
    best_bid: DecimalJson | None = None
    best_ask: DecimalJson | None = None
    spread: DecimalJson | None = None
    mid_price: DecimalJson | None = None
    bids: list[OrderBookLevel] = []
    asks: list[OrderBookLevel] = []
    detail: str | None = None


class OrderBookEngine:
    """Bids, asks, and the sync state for a single market."""

    def __init__(self, exchange: str, market_id: int) -> None:
        self.exchange = exchange
        self.market_id = market_id
        self.status = BookStatus.SYNCING
        self._nonce: int | None = None
        self._bids: dict[Decimal, Decimal] = {}
        self._asks: dict[Decimal, Decimal] = {}
        self._detail: str | None = None

    def begin_sync(self) -> None:
        """A subscribe was sent and the previous book must not stay live."""

        self._clear()
        self._detail = None
        self.status = BookStatus.SYNCING

    def disconnect(self) -> None:
        self._clear()
        self._detail = None
        self.status = BookStatus.DISCONNECTED

    def invalidate(self, detail: str) -> None:
        self._clear()
        self._detail = detail
        self.status = BookStatus.INVALID

    def begin_resync(self, detail: str) -> None:
        self._clear()
        self._detail = detail
        self.status = BookStatus.RESYNCING

    def apply_snapshot(self, incoming: IncomingOrderBook) -> str:
        """Replace the book. Returns ``applied``, ``invalid``, or ``ignored``."""

        if self.status == BookStatus.DISCONNECTED:
            return "ignored"
        problem = _payload_problem(incoming, snapshot=True)
        if problem is not None:
            self.invalidate(problem)
            return "invalid"
        if _replace(self, incoming) is not None:
            return "invalid"
        assert incoming.nonce is not None
        self._nonce = incoming.nonce
        self._detail = None
        self.status = BookStatus.LIVE
        return "applied"

    def apply_update(self, incoming: IncomingOrderBook) -> str:
        """Apply a delta. A continuity failure invalidates immediately."""

        if self.status != BookStatus.LIVE:
            return "ignored"
        problem = _payload_problem(incoming, snapshot=False)
        if problem is not None:
            self.invalidate(problem)
            return "invalid"
        reason = _continuity(self._nonce, incoming)
        if reason is not None:
            self.invalidate(reason)
            return "invalid"
        if _merge(self, incoming) is not None:
            return "invalid"
        assert incoming.nonce is not None
        self._nonce = incoming.nonce
        self._detail = None
        self.status = BookStatus.LIVE
        return "applied"

    def view(self) -> OrderBookView:
        live = self.status == BookStatus.LIVE
        bids = _ranked(self._bids, descending=True) if live else []
        asks = _ranked(self._asks, descending=False) if live else []
        best_bid = bids[0].price if bids else None
        best_ask = asks[0].price if asks else None
        spread: Decimal | None = None
        mid: Decimal | None = None
        if best_bid is not None and best_ask is not None:
            spread = best_ask - best_bid
            mid = (best_bid + best_ask) / Decimal(2)
        return OrderBookView(
            exchange=self.exchange,
            market_id=self.market_id,
            status=self.status.value,
            nonce=self._nonce if live else None,
            best_bid=best_bid,
            best_ask=best_ask,
            spread=spread,
            mid_price=mid,
            bids=bids,
            asks=asks,
            detail=self._detail,
        )

    def _clear(self) -> None:
        self._bids = {}
        self._asks = {}
        self._nonce = None


def _payload_problem(incoming: IncomingOrderBook, *, snapshot: bool) -> str | None:
    if incoming.problem is not None:
        return incoming.problem
    if incoming.code not in (None, 0):
        return "snapshot rejected" if snapshot else "update rejected"
    if snapshot and incoming.nonce is None:
        return "missing nonce"
    return None


def _continuity(current: int | None, incoming: IncomingOrderBook) -> str | None:
    """Nonce chain required before a delta can be applied.

    Lighter continuity is ``begin_nonce`` against the previous ``nonce``.
    A repeated nonce is a duplicate. A higher ``begin_nonce`` is a gap.
    Anything else that does not continue the chain is out of order.
    """

    if current is None or incoming.nonce is None:
        return "missing nonce"
    if incoming.begin_nonce is None:
        return "missing begin_nonce"
    if incoming.nonce == current:
        return "duplicate nonce"
    if incoming.begin_nonce == current and incoming.nonce > current:
        return None
    if incoming.begin_nonce > current:
        return "nonce gap"
    return "out of order nonce"


def _replace(engine: OrderBookEngine, incoming: IncomingOrderBook) -> str | None:
    return _write(engine, incoming, replace=True)


def _merge(engine: OrderBookEngine, incoming: IncomingOrderBook) -> str | None:
    return _write(engine, incoming, replace=False)


def _write(engine: OrderBookEngine, incoming: IncomingOrderBook, *, replace: bool) -> str | None:
    bids = {} if replace else dict(engine._bids)
    asks = {} if replace else dict(engine._asks)
    bid_problem = _merge_side(bids, incoming.bids)
    if bid_problem is not None:
        engine.invalidate(bid_problem)
        return bid_problem
    ask_problem = _merge_side(asks, incoming.asks)
    if ask_problem is not None:
        engine.invalidate(ask_problem)
        return ask_problem
    engine._bids = bids
    engine._asks = asks
    return None


def _merge_side(book: dict[Decimal, Decimal], levels: tuple[BookLevel, ...]) -> str | None:
    for level in levels:
        if level.size < 0:
            return "negative size"
        if level.size == 0:
            book.pop(level.price, None)
        else:
            book[level.price] = level.size
    return None


def _ranked(levels: dict[Decimal, Decimal], *, descending: bool) -> list[OrderBookLevel]:
    cumulative = Decimal(0)
    ranked: list[OrderBookLevel] = []
    for price in sorted(levels, reverse=descending):
        size = levels[price]
        cumulative += size
        ranked.append(OrderBookLevel(price=price, size=size, cumulative=cumulative))
    return ranked
