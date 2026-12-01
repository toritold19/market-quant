"""Market-flow readings from a trade history and a synchronized book.

This module does not know which exchange produced the inputs. Resting size,
executed quantity, and derived readings stay separate. A book that is not
live contributes no depth. Missing sides are skipped, not guessed.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.decimals import DecimalJson
from app.domain.order_book import OrderBookView
from app.domain.trades import AggressorSide, Trade, TradeEngine

MetricStatus = Literal["live", "stale", "unavailable", "initializing", "invalid"]
_SHOW_NUMBERS = frozenset({"live", "stale"})


@dataclass(frozen=True)
class FlowConfig:
    """Windows and thresholds. Values are reported with the readings that use them."""

    history_limit: int = 2000
    book_samples: int = 200
    volume_windows_ms: tuple[int, ...] = (60_000, 300_000)
    activity_buckets: int = 12
    large_min_sample: int = 20
    large_percentile: Decimal = Decimal("0.95")
    large_absolute_quantity: Decimal | None = None
    liquidity_ranges: tuple[Decimal, ...] = (Decimal("0.001"), Decimal("0.005"))
    sweep_window_ms: int = 1_000
    sweep_lookback_ms: int = 60_000
    absorption_window_ms: int = 5_000
    absorption_min_trades: int = 4
    absorption_dominant_ratio: Decimal = Decimal("0.70")
    absorption_max_progress: Decimal = Decimal("0.0005")
    delta_window_ms: int = 60_000
    cvd_points: int = 40


@dataclass(frozen=True)
class BookSample:
    timestamp_ms: int
    mid_price: Decimal
    bids: tuple[tuple[Decimal, Decimal], ...]
    asks: tuple[tuple[Decimal, Decimal], ...]


class VolumeWindow(BaseModel):
    model_config = ConfigDict(frozen=True)

    window_ms: int
    status: MetricStatus
    base_quantity: DecimalJson | None = None
    trade_count: int | None = None
    usd_amount: DecimalJson | None = None


class VolumeReading(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: MetricStatus
    unit: Literal["base"] = "base"
    windows: list[VolumeWindow] = Field(default_factory=list)
    activity: list[DecimalJson] | None = None


class LargeTrade(BaseModel):
    model_config = ConfigDict(frozen=True)

    trade_id: str
    timestamp_ms: int
    price: DecimalJson
    quantity: DecimalJson
    aggressor_side: Literal["buy", "sell", "unknown"]


class LargeTrades(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: MetricStatus
    threshold: DecimalJson | None = None
    threshold_kind: Literal["percentile", "absolute"] | None = None
    sample_size: int = 0
    minimum_sample: int = 0
    percentile: DecimalJson | None = None
    window_ms: int | None = None
    trades: list[LargeTrade] = Field(default_factory=list)


class DepthRange(BaseModel):
    model_config = ConfigDict(frozen=True)

    range: DecimalJson
    bid_depth: DecimalJson | None = None
    ask_depth: DecimalJson | None = None
    ratio: DecimalJson | None = None
    imbalance: DecimalJson | None = None


class Liquidity(BaseModel):
    """Resting size. This is not executed quantity."""

    model_config = ConfigDict(frozen=True)

    status: MetricStatus
    unit: Literal["base"] = "base"
    best_bid: DecimalJson | None = None
    best_ask: DecimalJson | None = None
    spread: DecimalJson | None = None
    mid_price: DecimalJson | None = None
    window_ms: int | None = None
    ranges: list[DepthRange] = Field(default_factory=list)


class SweepEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["confirmed", "heuristic"]
    side: Literal["buy", "sell"]
    trade_ids: list[str]
    prices: list[DecimalJson]
    quantity: DecimalJson
    started_ms: int
    ended_ms: int
    evidence: list[str]


class Sweeps(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: MetricStatus
    window_ms: int
    events: list[SweepEvent] = Field(default_factory=list)


class AbsorptionEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["confirmed", "potential"]
    aggressive_side: Literal["buy", "sell"]
    aggressive_quantity: DecimalJson
    other_quantity: DecimalJson
    price_progress: DecimalJson
    started_ms: int
    ended_ms: int
    price_low: DecimalJson
    price_high: DecimalJson
    evidence: list[str]


class Absorption(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: MetricStatus
    window_ms: int
    events: list[AbsorptionEvent] = Field(default_factory=list)


class CvdPoint(BaseModel):
    model_config = ConfigDict(frozen=True)

    timestamp_ms: int
    cvd: DecimalJson


class RecentTrade(BaseModel):
    model_config = ConfigDict(frozen=True)

    trade_id: str
    timestamp_ms: int
    price: DecimalJson
    quantity: DecimalJson
    aggressor_side: Literal["buy", "sell", "unknown"]


class DeltaReading(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: MetricStatus
    cvd_status: MetricStatus
    window_ms: int
    unit: Literal["base"] = "base"
    delta: DecimalJson | None = None
    buy_quantity: DecimalJson | None = None
    sell_quantity: DecimalJson | None = None
    known_side_percent: DecimalJson | None = None
    cvd: DecimalJson | None = None
    cvd_points: list[CvdPoint] = Field(default_factory=list)


class MarketFlow(BaseModel):
    model_config = ConfigDict(frozen=True)

    exchange: str
    market_id: int
    instrument: str | None = None
    last_trade_price: DecimalJson | None = None
    feed_status: MetricStatus
    volume: VolumeReading
    large_trades: LargeTrades
    liquidity: Liquidity
    sweeps: Sweeps
    absorption: Absorption
    delta: DeltaReading
    recent_trades: list[RecentTrade] = Field(default_factory=list)


class MarketFlowState:
    """Trade history plus recent live book samples for one market."""

    def __init__(
        self,
        exchange: str,
        market_id: int,
        config: FlowConfig | None = None,
    ) -> None:
        self.config = config or FlowConfig()
        self.trades = TradeEngine(exchange, market_id, limit=self.config.history_limit)
        self._samples: deque[BookSample] = deque(maxlen=max(1, self.config.book_samples))

    def note_book(self, view: OrderBookView, timestamp_ms: int | None) -> None:
        """Keep a live book observation when the venue timestamped it.

        Samples without a timestamp are not stored. Liquidity still reads the
        current live view, which does not need a timestamp.
        """

        if view.status != "live" or timestamp_ms is None or view.mid_price is None:
            return
        if view.exchange != self.trades.exchange or view.market_id != self.trades.market_id:
            return
        self._samples.append(
            BookSample(
                timestamp_ms=timestamp_ms,
                mid_price=view.mid_price,
                bids=tuple((level.price, level.size) for level in view.bids),
                asks=tuple((level.price, level.size) for level in view.asks),
            )
        )

    def view(
        self,
        book: OrderBookView | None,
        now_ms: int,
        period_ms: int | None = None,
    ) -> MarketFlow:
        """Read the flow.

        ``period_ms`` is the selected candle period. Volume, the large-trade
        lookback, the liquidity context, and delta then use that one period.
        Sweeps and absorption stay short detectors, capped so they cannot
        extend past it. Omitting the period keeps the configured windows.
        """

        return _compute(self.trades, tuple(self._samples), book, now_ms, self.config, period_ms)


def _compute(
    engine: TradeEngine,
    samples: tuple[BookSample, ...],
    book: OrderBookView | None,
    now_ms: int,
    config: FlowConfig,
    period_ms: int | None = None,
) -> MarketFlow:
    trades = engine.ordered()
    feed = _feed_status(engine)
    last_price = engine.last_trade_price if feed in _SHOW_NUMBERS else None
    context_ms = period_ms if period_ms is not None else _default_context_ms(config)
    return MarketFlow(
        exchange=engine.exchange,
        market_id=engine.market_id,
        instrument=engine.instrument,
        last_trade_price=last_price,
        feed_status=feed,
        volume=_volume(engine, trades, now_ms, config, feed, period_ms),
        large_trades=_large_trades(engine, trades, now_ms, config, feed, period_ms),
        liquidity=_liquidity(book, config, context_ms),
        sweeps=_sweeps(engine, trades, samples, now_ms, config, feed, period_ms),
        absorption=_absorption(engine, trades, samples, now_ms, config, feed, period_ms),
        delta=_delta(engine, trades, now_ms, config, feed, period_ms),
        recent_trades=_recent_trades(trades, feed),
    )


def _default_context_ms(config: FlowConfig) -> int:
    windows = config.volume_windows_ms or (config.delta_window_ms,)
    return windows[0]


def _feed_status(engine: TradeEngine) -> MetricStatus:
    return engine.status.value


def _window_status(
    engine: TradeEngine,
    feed: MetricStatus,
    start_ms: int,
    end_ms: int,
) -> MetricStatus:
    if feed != "live":
        return feed
    if engine.overlaps_gap(start_ms, end_ms):
        return "stale"
    return "live"


def _in_window(trades: Sequence[Trade], start_ms: int, end_ms: int) -> list[Trade]:
    return [trade for trade in trades if start_ms <= trade.timestamp_ms <= end_ms]


def _volume(
    engine: TradeEngine,
    trades: list[Trade],
    now_ms: int,
    config: FlowConfig,
    feed: MetricStatus,
    period_ms: int | None,
) -> VolumeReading:
    windows: list[VolumeWindow] = []
    windows_ms = (period_ms,) if period_ms is not None else config.volume_windows_ms
    for window_ms in windows_ms:
        start_ms = now_ms - window_ms
        status = _window_status(engine, feed, start_ms, now_ms)
        selected = _in_window(trades, start_ms, now_ms)
        if status not in _SHOW_NUMBERS:
            windows.append(VolumeWindow(window_ms=window_ms, status=status))
            continue
        usd = _complete_usd(selected)
        windows.append(
            VolumeWindow(
                window_ms=window_ms,
                status=status,
                base_quantity=sum((trade.quantity for trade in selected), Decimal(0)),
                trade_count=len(selected),
                usd_amount=usd,
            )
        )
    primary = windows[0].status if windows else feed
    activity = None
    if windows and primary in _SHOW_NUMBERS:
        activity = _activity(trades, now_ms, windows[0].window_ms, config.activity_buckets)
    return VolumeReading(status=primary, windows=windows, activity=activity)


def _complete_usd(trades: Sequence[Trade]) -> Decimal | None:
    """USD amount only when every print in the set carried one. Never price times size."""

    if not trades:
        return Decimal(0)
    total = Decimal(0)
    for trade in trades:
        if trade.notional_usd is None:
            return None
        total += trade.notional_usd
    return total


def _activity(trades: Sequence[Trade], now_ms: int, window_ms: int, buckets: int) -> list[Decimal]:
    count = max(1, buckets)
    width = max(1, window_ms // count)
    start = now_ms - window_ms
    totals = [Decimal(0) for _ in range(count)]
    for trade in trades:
        if trade.timestamp_ms < start or trade.timestamp_ms > now_ms:
            continue
        index = min(count - 1, (trade.timestamp_ms - start) // width)
        totals[index] += trade.quantity
    return totals


def _large_trades(
    engine: TradeEngine,
    trades: list[Trade],
    now_ms: int,
    config: FlowConfig,
    feed: MetricStatus,
    period_ms: int | None,
) -> LargeTrades:
    windows = config.volume_windows_ms or (config.delta_window_ms,)
    window_ms = period_ms if period_ms is not None else max(windows)
    start_ms = now_ms - window_ms
    sample_trades = _in_window(trades, start_ms, now_ms)
    sample = [trade.quantity for trade in sample_trades]
    base = LargeTrades(
        status=feed if feed != "live" else "initializing",
        sample_size=len(sample),
        minimum_sample=config.large_min_sample,
        percentile=config.large_percentile,
        window_ms=window_ms,
    )
    if feed not in _SHOW_NUMBERS:
        return base.model_copy(update={"status": feed})
    if config.large_absolute_quantity is not None:
        threshold = config.large_absolute_quantity
        kind: Literal["percentile", "absolute"] = "absolute"
    elif len(sample) < config.large_min_sample:
        return base
    else:
        threshold = _percentile(sample, config.large_percentile)
        kind = "percentile"
    status = _window_status(engine, feed, start_ms, now_ms)
    selected = [
        trade
        for trade in _in_window(trades, start_ms, now_ms)
        if trade.quantity >= threshold
    ]
    selected.sort(key=lambda trade: (trade.timestamp_ms, trade.trade_id), reverse=True)
    shown = [
        LargeTrade(
            trade_id=trade.trade_id,
            timestamp_ms=trade.timestamp_ms,
            price=trade.price,
            quantity=trade.quantity,
            aggressor_side=trade.aggressor_side.value,
        )
        for trade in selected[:8]
    ]
    return LargeTrades(
        status=status,
        threshold=threshold,
        threshold_kind=kind,
        sample_size=len(sample),
        minimum_sample=config.large_min_sample,
        percentile=config.large_percentile,
        window_ms=window_ms,
        trades=shown,
    )


def _percentile(values: list[Decimal], fraction: Decimal) -> Decimal:
    ordered = sorted(values)
    count = len(ordered)
    rank = int((fraction * Decimal(count)).to_integral_value(rounding=ROUND_CEILING))
    index = min(count - 1, max(0, rank - 1))
    return ordered[index]


def _liquidity(book: OrderBookView | None, config: FlowConfig, context_ms: int) -> Liquidity:
    """Current live book, labeled with the selected period. Depth is not averaged."""

    status = _book_status(book)
    if status != "live" or book is None:
        return Liquidity(status=status, window_ms=context_ms)
    ranges: list[DepthRange] = []
    for span in config.liquidity_ranges:
        if book.mid_price is None:
            ranges.append(DepthRange(range=span))
            continue
        bids = tuple((level.price, level.size) for level in book.bids)
        asks = tuple((level.price, level.size) for level in book.asks)
        bid = _depth(bids, book.mid_price, span, bid=True)
        ask = _depth(asks, book.mid_price, span, bid=False)
        ratio = bid / ask if ask > 0 else None
        imbalance = (bid - ask) / (bid + ask) if (bid + ask) > 0 else None
        ranges.append(
            DepthRange(range=span, bid_depth=bid, ask_depth=ask, ratio=ratio, imbalance=imbalance)
        )
    return Liquidity(
        status="live",
        best_bid=book.best_bid,
        best_ask=book.best_ask,
        spread=book.spread,
        mid_price=book.mid_price,
        window_ms=context_ms,
        ranges=ranges,
    )


def _book_status(book: OrderBookView | None) -> MetricStatus:
    if book is None:
        return "unavailable"
    if book.status == "live":
        return "live"
    if book.status in {"syncing", "resyncing"}:
        return "initializing"
    if book.status == "invalid":
        return "invalid"
    return "unavailable"


def _depth(
    levels: tuple[tuple[Decimal, Decimal], ...],
    mid: Decimal,
    span: Decimal,
    *,
    bid: bool,
) -> Decimal:
    low = mid * (Decimal(1) - span)
    high = mid * (Decimal(1) + span)
    total = Decimal(0)
    for price, size in levels:
        if bid and low <= price <= mid:
            total += size
        elif not bid and mid <= price <= high:
            total += size
    return total


def _sweeps(
    engine: TradeEngine,
    trades: list[Trade],
    samples: tuple[BookSample, ...],
    now_ms: int,
    config: FlowConfig,
    feed: MetricStatus,
    period_ms: int | None,
) -> Sweeps:
    detector_ms = _inside(config.sweep_window_ms, period_ms)
    lookback_ms = _inside(config.sweep_lookback_ms, period_ms)
    start_ms = now_ms - lookback_ms
    status = _window_status(engine, feed, start_ms, now_ms)
    if status not in _SHOW_NUMBERS:
        return Sweeps(status=status, window_ms=detector_ms)
    selected = _in_window(trades, start_ms, now_ms)
    if selected and all(trade.aggressor_side == AggressorSide.UNKNOWN for trade in selected):
        return Sweeps(status="unavailable", window_ms=detector_ms)
    events = _sweep_events(selected, samples, detector_ms)
    return Sweeps(status=status, window_ms=detector_ms, events=events)


def _sweep_events(
    trades: Sequence[Trade],
    samples: tuple[BookSample, ...],
    detector_ms: int,
) -> list[SweepEvent]:
    used: set[str] = set()
    events: list[SweepEvent] = []
    grouped: dict[str, list[Trade]] = {}
    for trade in trades:
        if trade.taker_order_id and trade.aggressor_side != AggressorSide.UNKNOWN:
            grouped.setdefault(trade.taker_order_id, []).append(trade)
    for taker_id, group in grouped.items():
        for cluster in _span_groups(group, detector_ms):
            event = _sweep_from_cluster(cluster, taker_id, samples, confirmed=True)
            if event is None:
                continue
            events.append(event)
            used.update(event.trade_ids)
    remaining = [
        trade
        for trade in trades
        if trade.trade_id not in used and trade.aggressor_side != AggressorSide.UNKNOWN
    ]
    for cluster in _heuristic_clusters(remaining, detector_ms):
        event = _sweep_from_cluster(cluster, None, samples, confirmed=False)
        if event is None:
            continue
        if any(trade_id in used for trade_id in event.trade_ids):
            continue
        events.append(event)
        used.update(event.trade_ids)
    events.sort(key=lambda event: event.ended_ms, reverse=True)
    return events[:8]


def _span_groups(trades: Sequence[Trade], window_ms: int) -> list[list[Trade]]:
    ordered = sorted(trades, key=lambda trade: (trade.timestamp_ms, trade.trade_id))
    groups: list[list[Trade]] = []
    current: list[Trade] = []
    for trade in ordered:
        if not current or trade.timestamp_ms - current[0].timestamp_ms <= window_ms:
            current.append(trade)
        else:
            groups.append(current)
            current = [trade]
    if current:
        groups.append(current)
    return groups


def _heuristic_clusters(trades: Sequence[Trade], window_ms: int) -> list[list[Trade]]:
    ordered = sorted(trades, key=lambda trade: (trade.timestamp_ms, trade.trade_id))
    clusters: list[list[Trade]] = []
    index = 0
    while index < len(ordered):
        start = ordered[index]
        cluster = [start]
        cursor = index + 1
        while cursor < len(ordered):
            trade = ordered[cursor]
            same_side = trade.aggressor_side == start.aggressor_side
            inside = trade.timestamp_ms - start.timestamp_ms <= window_ms
            if not same_side or not inside:
                break
            cluster.append(trade)
            cursor += 1
        prices = {trade.price for trade in cluster}
        if len(cluster) >= 2 and len(prices) >= 2:
            clusters.append(cluster)
            index = cursor
        else:
            index += 1
    return clusters


def _sweep_from_cluster(
    cluster: Sequence[Trade],
    taker_id: str | None,
    samples: tuple[BookSample, ...],
    *,
    confirmed: bool,
) -> SweepEvent | None:
    if len(cluster) < 2:
        return None
    prices = sorted({trade.price for trade in cluster})
    if len(prices) < 2:
        return None
    side = cluster[0].aggressor_side
    if side == AggressorSide.UNKNOWN or any(trade.aggressor_side != side for trade in cluster):
        return None
    started = min(trade.timestamp_ms for trade in cluster)
    ended = max(trade.timestamp_ms for trade in cluster)
    quantity = sum((trade.quantity for trade in cluster), Decimal(0))
    side_name: Literal["buy", "sell"] = "buy" if side == AggressorSide.BUY else "sell"
    evidence = [
        f"{len(cluster)} executed prints",
        f"aggressor {side_name}",
        f"base quantity {quantity}",
        f"prices {' '.join(format(price, 'f') for price in prices)}",
    ]
    if confirmed and taker_id is not None:
        evidence.insert(0, f"taker order {taker_id} traded at more than one price")
    else:
        evidence.insert(0, "grouped by time and side; the taker order id was missing")
    evidence.append(_book_sweep_note(samples, prices, side, started, ended))
    return SweepEvent(
        kind="confirmed" if confirmed else "heuristic",
        side=side_name,
        trade_ids=[trade.trade_id for trade in cluster],
        prices=prices,
        quantity=quantity,
        started_ms=started,
        ended_ms=ended,
        evidence=evidence,
    )


def _book_sweep_note(
    samples: tuple[BookSample, ...],
    prices: Sequence[Decimal],
    side: AggressorSide,
    started_ms: int,
    ended_ms: int,
) -> str:
    before = [sample for sample in samples if sample.timestamp_ms <= started_ms]
    after = [sample for sample in samples if sample.timestamp_ms >= ended_ms]
    if not before or not after:
        return "no time-aligned book sample around the prints"
    earlier = before[-1]
    later = after[0]
    if earlier.timestamp_ms == later.timestamp_ms:
        return "no separate book sample after the prints"
    decreased = 0
    for price in prices:
        if _resting_size(later, price, side) < _resting_size(earlier, price, side):
            decreased += 1
    if decreased >= 2:
        return "resting size decreased at more than one of those prices"
    if decreased == 1:
        return "resting size decreased at one of those prices"
    return "book samples did not show resting size decrease at those prices"


def _resting_size(sample: BookSample, price: Decimal, side: AggressorSide) -> Decimal:
    levels = sample.asks if side == AggressorSide.BUY else sample.bids
    for level_price, size in levels:
        if level_price == price:
            return size
    return Decimal(0)


def _absorption(
    engine: TradeEngine,
    trades: list[Trade],
    samples: tuple[BookSample, ...],
    now_ms: int,
    config: FlowConfig,
    feed: MetricStatus,
    period_ms: int | None,
) -> Absorption:
    window_ms = _inside(config.absorption_window_ms, period_ms)
    start_ms = now_ms - window_ms
    status = _window_status(engine, feed, start_ms, now_ms)
    if status not in _SHOW_NUMBERS:
        return Absorption(status=status, window_ms=window_ms)
    selected = _in_window(trades, start_ms, now_ms)
    if selected and all(trade.aggressor_side == AggressorSide.UNKNOWN for trade in selected):
        return Absorption(status="unavailable", window_ms=window_ms)
    event = _absorption_event(selected, samples, start_ms, now_ms, config)
    events = [event] if event is not None else []
    return Absorption(status=status, window_ms=window_ms, events=events)


def _absorption_event(
    trades: Sequence[Trade],
    samples: tuple[BookSample, ...],
    start_ms: int,
    end_ms: int,
    config: FlowConfig,
) -> AbsorptionEvent | None:
    """One candidate for the window, or none.

    Confirmed requires every one of these, from the prints and the book:

    - at least ``absorption_min_trades`` prints with a known side
    - that side is at least ``absorption_dominant_ratio`` of known-side quantity
    - no print in the window has an unknown side
    - price range over the lowest price stays within ``absorption_max_progress``
    - a book sample at or before the first print and another at or after the last
    - opposing resting size falls between those samples
    - the fall is greater than zero and no larger than the aggressive base quantity

    A fall larger than the executed size can be cancellation. That stays potential.
    A missing or unbracketed book stays potential. A book that does not fall is
    not absorption. ``start_ms`` and ``end_ms`` bound the candidate window; the
    book comparison uses the print timestamps inside it.
    """

    del start_ms, end_ms
    known = [trade for trade in trades if trade.aggressor_side != AggressorSide.UNKNOWN]
    if len(known) < config.absorption_min_trades:
        return None
    buy = _quantity(known, AggressorSide.BUY)
    sell = _quantity(known, AggressorSide.SELL)
    total = buy + sell
    if total <= 0:
        return None
    if buy >= sell:
        side: Literal["buy", "sell"] = "buy"
        dominant = buy
        other = sell
    else:
        side = "sell"
        dominant = sell
        other = buy
    if dominant / total < config.absorption_dominant_ratio:
        return None
    prices = [trade.price for trade in known]
    low = min(prices)
    high = max(prices)
    if low <= 0:
        return None
    progress = (high - low) / low
    if progress > config.absorption_max_progress:
        return None
    unknown = len(trades) - len(known)
    span = config.liquidity_ranges[0] if config.liquidity_ranges else Decimal("0.001")
    book_note, verdict = _absorption_book(known, samples, side, span, dominant)
    if verdict == "flat":
        return None
    evidence = [
        f"aggressive {side} base quantity {dominant}",
        f"opposing aggressive base quantity {other}",
        f"price range over the first price {progress}",
        f"progress limit {config.absorption_max_progress}",
        f"known-side trades {len(known)}",
        f"trades with an unknown side {unknown}",
        book_note,
    ]
    confirmed = verdict == "attributed" and unknown == 0
    if verdict == "unattributed":
        evidence.append("resting drop exceeds executed size, so this stays potential")
    elif verdict == "unobserved":
        evidence.append("the book was not time-aligned, so this stays potential")
    elif unknown:
        evidence.append("side was missing on at least one print, so this stays potential")
    return AbsorptionEvent(
        kind="confirmed" if confirmed else "potential",
        aggressive_side=side,
        aggressive_quantity=dominant,
        other_quantity=other,
        price_progress=progress,
        started_ms=min(trade.timestamp_ms for trade in known),
        ended_ms=max(trade.timestamp_ms for trade in known),
        price_low=low,
        price_high=high,
        evidence=evidence,
    )


def _absorption_book(
    trades: Sequence[Trade],
    samples: tuple[BookSample, ...],
    side: Literal["buy", "sell"],
    span: Decimal,
    aggressive_quantity: Decimal,
) -> tuple[str, str]:
    """Return the note and a verdict: unobserved, flat, unattributed, or attributed."""

    first = min(trade.timestamp_ms for trade in trades)
    last = max(trade.timestamp_ms for trade in trades)
    before = [sample for sample in samples if sample.timestamp_ms <= first]
    after = [sample for sample in samples if sample.timestamp_ms >= last]
    if not before or not after:
        return "no time-aligned book sample bracketing the prints", "unobserved"
    earlier = before[-1]
    later = after[0]
    if earlier.timestamp_ms == later.timestamp_ms:
        return "book samples do not separate the prints", "unobserved"
    bracket = [
        sample
        for sample in samples
        if earlier.timestamp_ms <= sample.timestamp_ms <= later.timestamp_ms
    ]
    depths = [_opposing_depth(sample, side, span) for sample in bracket]
    start_depth = depths[0]
    trough = min(depths)
    end_depth = depths[-1]
    drop = start_depth - trough
    note = (
        f"opposing resting size start {start_depth}, low {trough}, end {end_depth}, "
        f"drop {drop}, aggressive base quantity {aggressive_quantity}, range {span}, "
        f"samples {earlier.timestamp_ms} {later.timestamp_ms}"
    )
    if drop <= 0:
        return f"{note}; opposing size did not decrease", "flat"
    if drop > aggressive_quantity:
        return f"{note}; drop exceeds executed size", "unattributed"
    return f"{note}; drop is within executed size", "attributed"


def _opposing_depth(sample: BookSample, side: Literal["buy", "sell"], span: Decimal) -> Decimal:
    levels = sample.asks if side == "buy" else sample.bids
    return _depth(levels, sample.mid_price, span, bid=side == "sell")


def _recent_trades(trades: Sequence[Trade], feed: MetricStatus) -> list[RecentTrade]:
    if feed not in _SHOW_NUMBERS:
        return []
    chosen = list(trades[-30:])
    chosen.reverse()
    return [
        RecentTrade(
            trade_id=trade.trade_id,
            timestamp_ms=trade.timestamp_ms,
            price=trade.price,
            quantity=trade.quantity,
            aggressor_side=trade.aggressor_side.value,
        )
        for trade in chosen
    ]


def _delta(
    engine: TradeEngine,
    trades: list[Trade],
    now_ms: int,
    config: FlowConfig,
    feed: MetricStatus,
    period_ms: int | None,
) -> DeltaReading:
    window_ms = period_ms if period_ms is not None else config.delta_window_ms
    start_ms = now_ms - window_ms
    status = _window_status(engine, feed, start_ms, now_ms)
    cvd_status = _cvd_status(engine, feed)
    points = (
        _cvd_points(trades, engine.cvd, config.cvd_points) if cvd_status in _SHOW_NUMBERS else []
    )
    cvd_value = engine.cvd if cvd_status in _SHOW_NUMBERS and engine.known_session else None
    if cvd_status in _SHOW_NUMBERS and engine.known_session == 0 and engine.total_session == 0:
        cvd_value = Decimal(0) if feed == "live" else None
    empty = DeltaReading(
        status=status,
        cvd_status=cvd_status,
        window_ms=window_ms,
        cvd=cvd_value,
        cvd_points=points,
    )
    if status not in _SHOW_NUMBERS:
        return empty
    selected = _in_window(trades, start_ms, now_ms)
    if not selected:
        return empty.model_copy(
            update={
                "delta": Decimal(0),
                "buy_quantity": Decimal(0),
                "sell_quantity": Decimal(0),
            }
        )
    known = [trade for trade in selected if trade.aggressor_side != AggressorSide.UNKNOWN]
    percent = Decimal(len(known)) / Decimal(len(selected))
    if not known:
        return empty.model_copy(update={"status": "unavailable", "known_side_percent": percent})
    buy = _quantity(known, AggressorSide.BUY)
    sell = _quantity(known, AggressorSide.SELL)
    return empty.model_copy(
        update={
            "delta": buy - sell,
            "buy_quantity": buy,
            "sell_quantity": sell,
            "known_side_percent": percent,
        }
    )


def _inside(window_ms: int, period_ms: int | None) -> int:
    """Keep a short detector from extending past the selected period."""

    if period_ms is None:
        return window_ms
    return min(window_ms, period_ms)


def _quantity(trades: Sequence[Trade], side: AggressorSide) -> Decimal:
    return sum((trade.quantity for trade in trades if trade.aggressor_side == side), Decimal(0))


def _cvd_status(engine: TradeEngine, feed: MetricStatus) -> MetricStatus:
    if feed not in _SHOW_NUMBERS:
        return feed
    if engine.total_session > 0 and engine.known_session == 0:
        return "unavailable"
    return feed


def _cvd_points(trades: Sequence[Trade], session_cvd: Decimal, limit: int) -> list[CvdPoint]:
    signed: list[tuple[int, Decimal]] = []
    for trade in trades:
        if trade.aggressor_side == AggressorSide.BUY:
            signed.append((trade.timestamp_ms, trade.quantity))
        elif trade.aggressor_side == AggressorSide.SELL:
            signed.append((trade.timestamp_ms, -trade.quantity))
    recent = signed[-max(1, limit) :]
    if not recent:
        return []
    running = session_cvd - sum((quantity for _, quantity in recent), Decimal(0))
    points: list[CvdPoint] = []
    for timestamp_ms, quantity in recent:
        running += quantity
        points.append(CvdPoint(timestamp_ms=timestamp_ms, cvd=running))
    return points
