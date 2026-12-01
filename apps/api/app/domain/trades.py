"""Executed trades for one instrument.

The engine stores prints it was given. It does not read exchange payloads, infer
an aggressor, or fill in a missing id, timestamp, price, or quantity.
"""

from __future__ import annotations

from collections import OrderedDict
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class AggressorSide(StrEnum):
    BUY = "buy"
    SELL = "sell"
    UNKNOWN = "unknown"


class TradeFeedStatus(StrEnum):
    INITIALIZING = "initializing"
    LIVE = "live"
    STALE = "stale"
    UNAVAILABLE = "unavailable"
    INVALID = "invalid"


class Trade(BaseModel):
    """One executed print. ``notional_usd`` is set only when the provider had a USD amount."""

    model_config = ConfigDict(frozen=True)

    exchange: str
    market_id: int
    instrument: str | None
    trade_id: str
    timestamp_ms: int
    price: Decimal
    quantity: Decimal
    aggressor_side: AggressorSide
    notional_usd: Decimal | None = None
    taker_order_id: str | None = None
    trade_type: str | None = None


class TradeEngine:
    """Bounded trade history, deduplicated by trade id, for a single market."""

    def __init__(self, exchange: str, market_id: int, *, limit: int) -> None:
        self.exchange = exchange
        self.market_id = market_id
        self.status = TradeFeedStatus.INITIALIZING
        self.detail: str | None = None
        self._limit = max(1, limit)
        self._trades: dict[str, Trade] = {}
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._seen_limit = max(self._limit * 5, self._limit)
        self._cvd = Decimal(0)
        self._known_session = 0
        self._total_session = 0
        self._last: Trade | None = None
        self._instrument: str | None = None
        self._gaps: list[tuple[int, int]] = []
        self._gap_open: int | None = None

    def begin_sync(self) -> None:
        """A subscribe was sent. History stays. The feed is not live until confirmed."""

        if self._trades or self.status == TradeFeedStatus.STALE:
            self.status = TradeFeedStatus.STALE
        else:
            self.status = TradeFeedStatus.INITIALIZING
        self.detail = None

    def confirm(self, now_ms: int) -> None:
        """The exchange acknowledged this subscription or delivered a trade batch."""

        if self._gap_open is not None and now_ms > self._gap_open:
            self._gaps.append((self._gap_open, now_ms))
            if len(self._gaps) > 20:
                self._gaps = self._gaps[-20:]
        self._gap_open = None
        self.status = TradeFeedStatus.LIVE
        self.detail = None

    def disconnect(self, now_ms: int) -> None:
        """The upstream socket dropped. Retained prints are no longer live."""

        if self.status == TradeFeedStatus.LIVE and self._gap_open is None:
            self._gap_open = now_ms
        if self._trades or self.status == TradeFeedStatus.LIVE:
            self.status = TradeFeedStatus.STALE
        else:
            self.status = TradeFeedStatus.UNAVAILABLE
        self.detail = None

    def invalidate(self, detail: str) -> None:
        self.status = TradeFeedStatus.INVALID
        self.detail = detail

    def accept(self, trades: tuple[Trade, ...] | list[Trade]) -> int:
        """Insert new prints. Duplicates and other markets are ignored.

        Returns how many prints were stored. Out-of-order timestamps stay in
        the history and are ordered when the history is read. The cumulative
        delta adds the signed quantity of each accepted print with a known side.
        """

        added = 0
        for trade in trades:
            if trade.exchange != self.exchange or trade.market_id != self.market_id:
                continue
            if trade.trade_id in self._seen:
                continue
            self._remember(trade.trade_id)
            self._trades[trade.trade_id] = trade
            self._total_session += 1
            if trade.instrument:
                self._instrument = trade.instrument
            if trade.aggressor_side == AggressorSide.BUY:
                self._cvd += trade.quantity
                self._known_session += 1
            elif trade.aggressor_side == AggressorSide.SELL:
                self._cvd -= trade.quantity
                self._known_session += 1
            if self._last is None or trade.timestamp_ms > self._last.timestamp_ms:
                self._last = trade
            added += 1
        self._trim()
        return added

    def ordered(self) -> list[Trade]:
        return sorted(self._trades.values(), key=lambda trade: (trade.timestamp_ms, trade.trade_id))

    @property
    def last_trade_price(self) -> Decimal | None:
        if self._last is None:
            return None
        return self._last.price

    @property
    def instrument(self) -> str | None:
        return self._instrument

    @property
    def cvd(self) -> Decimal:
        return self._cvd

    @property
    def known_session(self) -> int:
        return self._known_session

    @property
    def total_session(self) -> int:
        return self._total_session

    @property
    def gaps(self) -> tuple[tuple[int, int], ...]:
        return tuple(self._gaps)

    @property
    def gap_open(self) -> int | None:
        return self._gap_open

    def overlaps_gap(self, start_ms: int, end_ms: int) -> bool:
        intervals = list(self._gaps)
        if self._gap_open is not None:
            intervals.append((self._gap_open, end_ms))
        for gap_start, gap_end in intervals:
            if gap_start < end_ms and gap_end > start_ms:
                return True
        return False

    def _remember(self, trade_id: str) -> None:
        self._seen[trade_id] = None
        while len(self._seen) > self._seen_limit:
            self._seen.popitem(last=False)

    def _trim(self) -> None:
        if len(self._trades) <= self._limit:
            return
        ordered = self.ordered()
        extra = len(ordered) - self._limit
        for trade in ordered[:extra]:
            self._trades.pop(trade.trade_id, None)
