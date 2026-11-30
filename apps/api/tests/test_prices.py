"""Displayed price is not the candle close unless that is the fallback."""

from decimal import Decimal

from app.domain.prices import select_displayed_price


def test_live_trade_price_wins_over_candle_close() -> None:
    displayed = select_displayed_price(
        last_trade_price=Decimal("11"),
        candle_close=Decimal("10"),
        snapshot_last_trade_price=Decimal("9"),
    )
    assert displayed.price == Decimal("11")
    assert displayed.source == "last_trade"


def test_candle_close_is_the_fallback_when_no_live_trade_exists() -> None:
    displayed = select_displayed_price(
        last_trade_price=None,
        candle_close=Decimal("10"),
        snapshot_last_trade_price=Decimal("9"),
    )
    assert displayed.price == Decimal("10")
    assert displayed.source == "candle_close"


def test_discovery_snapshot_is_used_only_before_a_candle() -> None:
    displayed = select_displayed_price(
        last_trade_price=None,
        candle_close=None,
        snapshot_last_trade_price=Decimal("9"),
    )
    assert displayed.price == Decimal("9")
    assert displayed.source == "snapshot"
    assert select_displayed_price().price is None
