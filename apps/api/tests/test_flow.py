"""Market-flow readings from trades and a synchronized book.

No exchange payload is read here. Book levels are used only while the book
view says it is live.
"""

from decimal import Decimal
from typing import Literal

from app.domain.flow import BookSample, FlowConfig, MarketFlowState
from app.domain.order_book import OrderBookLevel, OrderBookView
from app.domain.trades import AggressorSide, Trade

NOW = 1_700_000_100_000


def _config(**updates: object) -> FlowConfig:
    config = FlowConfig(
        volume_windows_ms=(1_000, 5_000),
        activity_buckets=4,
        large_min_sample=4,
        large_percentile=Decimal("0.75"),
        liquidity_ranges=(Decimal("0.01"), Decimal("0.05")),
        sweep_window_ms=1_000,
        sweep_lookback_ms=10_000,
        absorption_window_ms=5_000,
        absorption_min_trades=4,
        absorption_dominant_ratio=Decimal("0.7"),
        absorption_max_progress=Decimal("0.001"),
        delta_window_ms=5_000,
        cvd_points=10,
    )
    if not updates:
        return config
    return FlowConfig(**{**config.__dict__, **updates})


def _trade(
    trade_id: str,
    *,
    price: str = "100",
    quantity: str = "1",
    side: AggressorSide = AggressorSide.BUY,
    timestamp_ms: int = NOW - 100,
    taker: str | None = "taker",
    usd: str | None = None,
    market_id: int = 0,
) -> Trade:
    return Trade(
        exchange="lighter",
        market_id=market_id,
        instrument="ETH" if market_id == 0 else "SOL",
        trade_id=trade_id,
        timestamp_ms=timestamp_ms,
        price=Decimal(price),
        quantity=Decimal(quantity),
        aggressor_side=side,
        notional_usd=None if usd is None else Decimal(usd),
        taker_order_id=taker,
        trade_type="trade",
    )


def _state(*trades: Trade, config: FlowConfig | None = None) -> MarketFlowState:
    state = MarketFlowState("lighter", 0, config or _config())
    state.trades.confirm(NOW - 10_000)
    state.trades.accept(trades)
    return state


def _book(
    *,
    status: Literal["syncing", "live", "invalid", "resyncing", "disconnected"] = "live",
    bid: str = "100",
    ask: str = "101",
    bid_size: str = "2",
    ask_size: str = "1",
    far_bid: str | None = None,
    far_ask: str | None = None,
) -> OrderBookView:
    bids = [
        OrderBookLevel(
            price=Decimal(bid),
            size=Decimal(bid_size),
            cumulative=Decimal(bid_size),
        )
    ]
    asks = [
        OrderBookLevel(
            price=Decimal(ask),
            size=Decimal(ask_size),
            cumulative=Decimal(ask_size),
        )
    ]
    if far_bid is not None:
        bids.append(
            OrderBookLevel(price=Decimal(far_bid), size=Decimal("50"), cumulative=Decimal("52"))
        )
    if far_ask is not None:
        asks.append(
            OrderBookLevel(price=Decimal(far_ask), size=Decimal("50"), cumulative=Decimal("51"))
        )
    mid = (Decimal(bid) + Decimal(ask)) / 2
    return OrderBookView(
        exchange="lighter",
        market_id=0,
        status=status,
        best_bid=Decimal(bid),
        best_ask=Decimal(ask),
        spread=Decimal(ask) - Decimal(bid),
        mid_price=mid,
        bids=bids,
        asks=asks,
    )


def test_volume_uses_base_quantity_and_usd_only_when_every_print_has_it() -> None:
    state = _state(
        _trade("1", quantity="1.5", usd="150"),
        _trade("2", quantity="0.5", usd=None, timestamp_ms=NOW - 50),
    )
    flow = state.view(None, NOW)
    window = flow.volume.windows[0]
    assert flow.volume.unit == "base"
    assert window.status == "live"
    assert window.base_quantity == Decimal("2")
    assert window.trade_count == 2
    assert window.usd_amount is None
    assert flow.volume.activity is not None
    assert sum(flow.volume.activity, Decimal(0)) == Decimal("2")

    complete = _state(_trade("1", quantity="2", usd="10"), _trade("2", quantity="3", usd="30"))
    both = complete.view(None, NOW).volume.windows[0]
    assert both.base_quantity == Decimal("5")
    assert both.usd_amount == Decimal("40")


def test_large_trades_use_a_sample_threshold_and_keep_side() -> None:
    sizes = ["1", "1", "1", "10"]
    trades = [
        _trade(str(index), quantity=size, side=AggressorSide.SELL, timestamp_ms=NOW - 100 + index)
        for index, size in enumerate(sizes)
    ]
    flow = _state(*trades, config=_config(large_percentile=Decimal("0.95"))).view(None, NOW)
    assert flow.large_trades.status == "live"
    assert flow.large_trades.threshold_kind == "percentile"
    assert flow.large_trades.threshold == Decimal("10")
    assert len(flow.large_trades.trades) == 1
    assert flow.large_trades.trades[0].quantity == Decimal("10")
    assert flow.large_trades.trades[0].aggressor_side == "sell"
    assert flow.large_trades.trades[0].price == Decimal("100")

    short = _state(_trade("1", quantity="100")).view(None, NOW)
    assert short.large_trades.status == "initializing"
    assert short.large_trades.trades == []
    assert short.large_trades.threshold is None


def test_absolute_threshold_does_not_wait_for_a_sample() -> None:
    state = _state(
        _trade("1", quantity="2"),
        config=_config(large_absolute_quantity=Decimal("2")),
    )
    flow = state.view(None, NOW)
    assert flow.large_trades.status == "live"
    assert flow.large_trades.threshold_kind == "absolute"
    assert [trade.trade_id for trade in flow.large_trades.trades] == ["1"]


def test_liquidity_uses_only_a_live_book_and_separates_best_from_depth() -> None:
    book = _book(bid="100", ask="100.2", bid_size="4", ask_size="2", far_bid="96", far_ask="104")
    flow = _state().view(book, NOW)
    assert flow.liquidity.status == "live"
    assert flow.liquidity.best_bid == Decimal("100")
    assert flow.liquidity.best_ask == Decimal("100.2")
    near = flow.liquidity.ranges[0]
    assert near.range == Decimal("0.01")
    assert near.bid_depth == Decimal("4")
    assert near.ask_depth == Decimal("2")
    assert near.imbalance == (Decimal("4") - Decimal("2")) / Decimal("6")
    assert near.ratio == Decimal("2")
    wide = flow.liquidity.ranges[1]
    assert wide.bid_depth == Decimal("54")
    assert wide.ask_depth == Decimal("52")

    invalid = _book(status="invalid")
    hidden = _state().view(invalid, NOW).liquidity
    assert hidden.status == "invalid"
    assert hidden.best_bid is None
    assert hidden.ranges == []

    syncing = _state().view(_book(status="syncing"), NOW).liquidity
    assert syncing.status == "initializing"
    assert syncing.best_bid is None
    disconnected = _state().view(_book(status="disconnected"), NOW).liquidity
    assert disconnected.status == "unavailable"
    assert _state().view(None, NOW).liquidity.status == "unavailable"


def test_imbalance_is_empty_when_the_range_has_no_size() -> None:
    book = _book(bid="100", ask="101", bid_size="5", ask_size="5", far_bid="10", far_ask="1000")
    # Tight range around mid 100.5 does not include 100 or 101 when the span is tiny.
    state = _state(config=_config(liquidity_ranges=(Decimal("0.0001"),)))
    near = state.view(book, NOW).liquidity.ranges[0]
    assert near.bid_depth == Decimal(0)
    assert near.ask_depth == Decimal(0)
    assert near.imbalance is None
    assert near.ratio is None


def test_delta_and_cvd_skip_unknown_sides() -> None:
    flow = _state(
        _trade("1", quantity="2", side=AggressorSide.BUY),
        _trade("2", quantity="0.5", side=AggressorSide.SELL, timestamp_ms=NOW - 80),
        _trade("3", quantity="9", side=AggressorSide.UNKNOWN, taker=None, timestamp_ms=NOW - 70),
    ).view(None, NOW)
    assert flow.delta.status == "live"
    assert flow.delta.delta == Decimal("1.5")
    assert flow.delta.buy_quantity == Decimal("2")
    assert flow.delta.sell_quantity == Decimal("0.5")
    assert flow.delta.known_side_percent == Decimal("2") / Decimal("3")
    assert flow.delta.cvd == Decimal("1.5")
    assert flow.delta.cvd_points[-1].cvd == Decimal("1.5")
    assert flow.volume.windows[0].base_quantity == Decimal("11.5")


def test_delta_is_unavailable_when_no_side_is_known() -> None:
    flow = _state(
        _trade("1", side=AggressorSide.UNKNOWN, taker=None),
        _trade("2", side=AggressorSide.UNKNOWN, taker=None, timestamp_ms=NOW - 50),
    ).view(None, NOW)
    assert flow.delta.status == "unavailable"
    assert flow.delta.delta is None
    assert flow.delta.cvd is None
    assert flow.delta.cvd_status == "unavailable"
    assert flow.delta.known_side_percent == Decimal(0)
    assert flow.volume.windows[0].base_quantity == Decimal("2")


def test_cvd_resets_with_the_instrument() -> None:
    first = _state(_trade("1", quantity="4", side=AggressorSide.BUY))
    assert first.view(None, NOW).delta.cvd == Decimal("4")
    second = MarketFlowState("lighter", 1, _config())
    second.trades.confirm(NOW)
    second.trades.accept([_trade("9", market_id=1, quantity="1", side=AggressorSide.SELL)])
    assert second.view(None, NOW).delta.cvd == Decimal("-1")
    assert first.view(None, NOW).delta.cvd == Decimal("4")


def test_confirmed_sweep_shares_a_taker_id_and_a_single_print_is_not_one() -> None:
    flow = _state(
        _trade("1", price="100", timestamp_ms=NOW - 300, taker="order-a"),
        _trade("2", price="101", timestamp_ms=NOW - 200, taker="order-a"),
        _trade("3", price="102", timestamp_ms=NOW - 100, taker="order-b"),
    ).view(None, NOW)
    assert flow.sweeps.status == "live"
    assert len(flow.sweeps.events) == 1
    event = flow.sweeps.events[0]
    assert event.kind == "confirmed"
    assert event.side == "buy"
    assert event.trade_ids == ["1", "2"]
    assert event.quantity == Decimal("2")
    assert "order-a" in event.evidence[0]


def test_heuristic_sweep_is_not_called_confirmed_and_is_not_counted_twice() -> None:
    flow = _state(
        _trade("1", price="100", timestamp_ms=NOW - 400, taker=None),
        _trade("2", price="101", timestamp_ms=NOW - 300, taker=None),
        _trade("3", price="102", timestamp_ms=NOW - 200, taker="order-a"),
        _trade("4", price="103", timestamp_ms=NOW - 100, taker="order-a"),
    ).view(None, NOW)
    kinds = {(event.kind, tuple(event.trade_ids)) for event in flow.sweeps.events}
    assert ("heuristic", ("1", "2")) in kinds
    assert ("confirmed", ("3", "4")) in kinds
    flat = [trade_id for event in flow.sweeps.events for trade_id in event.trade_ids]
    assert len(flat) == len(set(flat))


def test_a_price_move_without_several_prints_is_not_a_sweep() -> None:
    state = _state(_trade("1", price="100"))
    state.note_book(_book(bid="100", ask="101"), NOW - 500)
    state.note_book(_book(bid="110", ask="111"), NOW - 50)
    flow = state.view(_book(bid="110", ask="111"), NOW)
    assert flow.sweeps.status == "live"
    assert flow.sweeps.events == []


def test_sweeps_do_not_merge_different_takers_sides_or_a_wide_gap() -> None:
    different_takers = _state(
        _trade("1", price="100", timestamp_ms=NOW - 300, taker="order-a"),
        _trade("2", price="101", timestamp_ms=NOW - 200, taker="order-b"),
    ).view(None, NOW)
    assert [event.kind for event in different_takers.sweeps.events] == ["heuristic"]

    different_sides = _state(
        _trade("1", price="100", timestamp_ms=NOW - 300, taker="order-a"),
        _trade(
            "2",
            price="101",
            timestamp_ms=NOW - 200,
            taker="order-a",
            side=AggressorSide.SELL,
        ),
    ).view(None, NOW)
    assert different_sides.sweeps.events == []

    missing_ids = _state(
        _trade("1", price="100", timestamp_ms=NOW - 300, taker=None),
        _trade("2", price="101", timestamp_ms=NOW - 200, taker=None),
    ).view(None, NOW)
    assert len(missing_ids.sweeps.events) == 1
    assert missing_ids.sweeps.events[0].kind == "heuristic"

    single_price = _state(
        _trade("1", price="100", timestamp_ms=NOW - 300, taker="order-a"),
        _trade("2", price="100", timestamp_ms=NOW - 200, taker="order-a"),
    ).view(None, NOW)
    assert single_price.sweeps.events == []

    late = _state(
        _trade("1", price="100", timestamp_ms=NOW - 5_000, taker="order-a"),
        _trade("2", price="101", timestamp_ms=NOW - 100, taker="order-a"),
    ).view(None, NOW)
    assert late.sweeps.events == []

    state = _state(_trade("1", price="100", timestamp_ms=NOW - 300, taker="order-a"))
    state.trades.accept([_trade("1", price="100", timestamp_ms=NOW - 300, taker="order-a")])
    state.trades.accept([_trade("2", price="101", timestamp_ms=NOW - 200, taker="order-a")])
    once = state.view(None, NOW)
    assert once.sweeps.events[0].trade_ids == ["1", "2"]
    assert once.recent_trades[0].trade_id == "2"


def test_sweeps_are_unavailable_when_the_side_is_unknown() -> None:
    flow = _state(
        _trade("1", side=AggressorSide.UNKNOWN, taker=None, price="100"),
        _trade("2", side=AggressorSide.UNKNOWN, taker=None, price="110", timestamp_ms=NOW - 50),
    ).view(None, NOW)
    assert flow.sweeps.status == "unavailable"
    assert flow.sweeps.events == []


def _buys(quantity: str = "1") -> list[Trade]:
    return [
        _trade(str(index), price="100.01", quantity=quantity, timestamp_ms=NOW - 400 + index)
        for index in range(4)
    ]


def test_absorption_is_confirmed_only_when_the_drop_fits_the_executed_size() -> None:
    state = _state(*_buys())
    state.note_book(_book(bid="100", ask="100.02", ask_size="10"), NOW - 450)
    state.note_book(_book(bid="100", ask="100.02", ask_size="7"), NOW - 50)
    event = state.view(_book(bid="100", ask="100.02", ask_size="7"), NOW).absorption.events[0]
    assert event.kind == "confirmed"
    assert event.aggressive_side == "buy"
    assert event.aggressive_quantity == Decimal("4")
    assert any("within executed size" in line for line in event.evidence)

    cancel = _state(*_buys())
    cancel.note_book(_book(bid="100", ask="100.02", ask_size="10"), NOW - 450)
    cancel.note_book(_book(bid="100", ask="100.02", ask_size="1"), NOW - 50)
    cancelled = cancel.view(None, NOW).absorption.events[0]
    assert cancelled.kind == "potential"
    assert any("exceeds executed size" in line for line in cancelled.evidence)

    sell = _state(
        *[
            _trade(
                str(index),
                price="99.99",
                quantity="1",
                side=AggressorSide.SELL,
                timestamp_ms=NOW - 400 + index,
            )
            for index in range(4)
        ]
    )
    sell.note_book(_book(bid="99.98", ask="100", bid_size="10"), NOW - 450)
    sell.note_book(_book(bid="99.98", ask="100", bid_size="8"), NOW - 50)
    sold = sell.view(None, NOW).absorption.events[0]
    assert sold.kind == "confirmed"
    assert sold.aggressive_side == "sell"

    unseen = _state(*_buys()).view(None, NOW)
    assert unseen.absorption.events[0].kind == "potential"
    assert any("bracketing" in line for line in unseen.absorption.events[0].evidence)

    stale = _state(*_buys())
    stale.note_book(_book(bid="100", ask="100.02", ask_size="10"), NOW - 20_000)
    stale.note_book(_book(bid="100", ask="100.02", ask_size="1"), NOW - 10_000)
    assert stale.view(None, NOW).absorption.events[0].kind == "potential"

    mixed = _state(
        *_buys(),
        _trade("9", side=AggressorSide.UNKNOWN, taker=None, timestamp_ms=NOW - 80),
    )
    mixed.note_book(_book(bid="100", ask="100.02", ask_size="10"), NOW - 450)
    mixed.note_book(_book(bid="100", ask="100.02", ask_size="7"), NOW - 50)
    assert mixed.view(None, NOW).absorption.events[0].kind == "potential"

    steady = _state(*_buys())
    steady.note_book(_book(bid="100", ask="100.02", ask_size="10"), NOW - 450)
    steady.note_book(_book(bid="100", ask="100.02", ask_size="10"), NOW - 50)
    assert steady.view(None, NOW).absorption.events == []


def test_a_wide_price_move_is_not_absorption() -> None:
    trades = [
        _trade("1", price="100", timestamp_ms=NOW - 300),
        _trade("2", price="100", timestamp_ms=NOW - 200),
        _trade("3", price="100", timestamp_ms=NOW - 100),
        _trade("4", price="110", timestamp_ms=NOW - 50),
    ]
    assert _state(*trades).view(None, NOW).absorption.events == []


def test_invalid_and_stale_states_do_not_look_live() -> None:
    state = _state(_trade("1", quantity="4", usd="40"))
    state.trades.disconnect(NOW - 10)
    stale = state.view(_book(), NOW)
    assert stale.feed_status == "stale"
    assert stale.volume.status == "stale"
    assert stale.volume.windows[0].base_quantity == Decimal("4")
    assert stale.liquidity.status == "live"
    assert stale.last_trade_price == Decimal("100")

    state.trades.invalidate("trade channel rejected")
    invalid = state.view(_book(status="invalid"), NOW)
    assert invalid.feed_status == "invalid"
    assert invalid.volume.status == "invalid"
    assert invalid.volume.windows[0].base_quantity is None
    assert invalid.delta.delta is None
    assert invalid.last_trade_price is None
    assert invalid.liquidity.status == "invalid"
    assert invalid.liquidity.best_bid is None


def test_a_disconnect_gap_keeps_the_overlapping_window_stale() -> None:
    state = _state(_trade("1", quantity="2", timestamp_ms=NOW - 100))
    state.trades.disconnect(NOW - 50)
    state.trades.confirm(NOW - 10)
    overlapping = state.view(None, NOW)
    assert overlapping.volume.windows[0].status == "stale"
    assert overlapping.volume.windows[0].base_quantity == Decimal("2")
    later = state.view(None, NOW + 5_000)
    assert later.volume.windows[0].status == "live"
    assert later.volume.windows[0].base_quantity == Decimal(0)


def test_the_selected_period_is_the_only_aligned_window() -> None:
    trades = [
        _trade("old", quantity="10", timestamp_ms=NOW - 90_000),
        _trade("new", quantity="1", timestamp_ms=NOW - 1_000),
    ]
    state = _state(*trades)
    minute = state.view(None, NOW, 60_000)
    five = state.view(None, NOW, 300_000)
    assert [window.window_ms for window in minute.volume.windows] == [60_000]
    assert minute.volume.windows[0].base_quantity == Decimal("1")
    assert [window.window_ms for window in five.volume.windows] == [300_000]
    assert five.volume.windows[0].base_quantity == Decimal("11")
    assert minute.delta.window_ms == 60_000
    assert minute.delta.delta == Decimal("1")
    assert five.delta.window_ms == 300_000
    assert five.delta.delta == Decimal("11")
    assert minute.delta.cvd == five.delta.cvd == Decimal("11")
    assert minute.large_trades.window_ms == 60_000
    assert minute.liquidity.window_ms == 60_000
    assert minute.sweeps.window_ms == 60_000
    assert minute.absorption.window_ms == 60_000
    assert five.sweeps.window_ms == 300_000
    assert five.absorption.window_ms == 300_000
    other = MarketFlowState("lighter", 1, _config())
    other.trades.confirm(NOW)
    assert other.view(None, NOW, 60_000).volume.windows[0].base_quantity == Decimal(0)
    assert other.view(None, NOW, 60_000).delta.cvd == Decimal(0)


def test_large_trade_lookback_follows_the_period_and_liquidity_is_not_averaged() -> None:
    small = [
        _trade(str(index), quantity="1", timestamp_ms=NOW - 100 + index) for index in range(4)
    ]
    state = _state(
        *small,
        _trade("huge", quantity="100", timestamp_ms=NOW - 90_000),
        config=_config(large_percentile=Decimal("0.95"), large_min_sample=4),
    )
    minute = state.view(None, NOW, 60_000)
    assert [trade.trade_id for trade in minute.large_trades.trades] == ["3", "2", "1", "0"]
    five = state.view(None, NOW, 300_000)
    assert [trade.trade_id for trade in five.large_trades.trades] == ["huge"]
    state.note_book(_book(ask_size="10"), NOW - 1_000)
    current = _book(ask_size="2")
    state.note_book(current, NOW - 10)
    depth = state.view(current, NOW, 60_000).liquidity.ranges[0].ask_depth
    assert depth == Decimal("2")


def test_sweeps_and_absorption_follow_the_selected_period() -> None:
    spaced = _state(
        _trade("1", price="100", timestamp_ms=NOW - 3_000, taker="order-a"),
        _trade("2", price="101", timestamp_ms=NOW - 1_000, taker="order-a"),
    )
    selected = spaced.view(None, NOW, 60_000)
    assert selected.sweeps.window_ms == 60_000
    assert [event.trade_ids for event in selected.sweeps.events] == [["1", "2"]]
    assert selected.sweeps.events[0].kind == "confirmed"
    assert spaced.view(None, NOW).sweeps.events == []
    outside = _state(
        _trade("1", price="100", timestamp_ms=NOW - 90_000, taker="order-a"),
        _trade("2", price="101", timestamp_ms=NOW - 1_000, taker="order-a"),
    ).view(None, NOW, 60_000)
    assert outside.sweeps.window_ms == 60_000
    assert outside.sweeps.events == []

    absorbed = _state(*_buys())
    absorbed.note_book(_book(bid="100", ask="100.02", ask_size="10"), NOW - 450)
    absorbed.note_book(_book(bid="100", ask="100.02", ask_size="7"), NOW - 50)
    reading = absorbed.view(None, NOW, 60_000).absorption
    assert reading.window_ms == 60_000
    assert reading.events[0].kind == "confirmed"
    assert absorbed.view(None, NOW, 100).absorption.events == []


def test_book_sample_without_a_timestamp_is_not_stored() -> None:
    state = _state()
    state.note_book(_book(), None)
    state.note_book(_book(status="invalid"), NOW)
    assert state.view(_book(), NOW).absorption.events == []


def test_direct_book_sample_is_not_required_for_the_public_state() -> None:
    # Guards the sample type used by the sweep note. A sample is not a trade.
    sample = BookSample(
        timestamp_ms=NOW,
        mid_price=Decimal("100"),
        bids=((Decimal("99"), Decimal("1")),),
        asks=((Decimal("101"), Decimal("1")),),
    )
    assert sample.mid_price == Decimal("100")
