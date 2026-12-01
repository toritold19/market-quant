"""Displayed price versus candle close.

``last_trade_price`` is a trade price. This service does not subscribe to the
trade channel, so a live trade price is only present when a caller has one
from a trade-price source. Candle close is the fallback. The discovery
snapshot is used only when neither live value is known, and it is never
copied from a candle close.
"""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from app.core.decimals import DecimalJson

PriceSource = Literal["last_trade", "candle_close", "snapshot"]


class DisplayedPrice(BaseModel):
    price: DecimalJson | None = None
    source: PriceSource | None = None


def select_displayed_price(
    *,
    last_trade_price: Decimal | None = None,
    candle_close: Decimal | None = None,
    snapshot_last_trade_price: Decimal | None = None,
) -> DisplayedPrice:
    if last_trade_price is not None:
        return DisplayedPrice(price=last_trade_price, source="last_trade")
    if candle_close is not None:
        return DisplayedPrice(price=candle_close, source="candle_close")
    if snapshot_last_trade_price is not None:
        return DisplayedPrice(price=snapshot_last_trade_price, source="snapshot")
    return DisplayedPrice(price=None, source=None)
