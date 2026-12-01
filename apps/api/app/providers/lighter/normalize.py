"""Map Lighter wire payloads onto normalized models."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.decimals import DecimalJson, parse_decimal
from app.domain.models import Candle, Instrument
from app.domain.order_book import BookLevel, IncomingOrderBook

logger = logging.getLogger(__name__)


class WireCandle(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    open_time_ms: int = Field(alias="t")
    open: DecimalJson = Field(alias="o")
    high: DecimalJson = Field(alias="h")
    low: DecimalJson = Field(alias="l")
    close: DecimalJson = Field(alias="c")
    base_volume: DecimalJson = Field(default=Decimal("0"), alias="v")
    quote_volume: DecimalJson = Field(default=Decimal("0"), alias="V")
    last_trade_id: int | None = Field(default=None, alias="i")


def candle_from_wire(
    item: dict[str, Any],
    *,
    exchange: str,
    market_id: int,
    resolution: str,
) -> Candle | None:
    try:
        wire = WireCandle.model_validate(item)
    except ValidationError:
        logger.warning("Skipping Lighter candle with invalid fields for market %s", market_id)
        return None
    if wire.open_time_ms < 0:
        logger.warning("Skipping Lighter candle with a negative timestamp")
        return None
    open_time = datetime.fromtimestamp(wire.open_time_ms / 1000, tz=UTC)
    return Candle(
        exchange=exchange,
        market_id=market_id,
        resolution=resolution,
        open_time=open_time,
        open_time_ms=wire.open_time_ms,
        open=wire.open,
        high=wire.high,
        low=wire.low,
        close=wire.close,
        base_volume=wire.base_volume,
        quote_volume=wire.quote_volume,
        last_trade_id=wire.last_trade_id,
    )


def normalize_order_book_details(payload: dict[str, Any], *, exchange: str) -> list[Instrument]:
    books: list[dict[str, Any]] = []
    for key in ("order_book_details", "spot_order_book_details"):
        section = payload.get(key) or []
        if not isinstance(section, list):
            logger.warning("Lighter %s was not a list", key)
            continue
        for item in section:
            if isinstance(item, dict):
                books.append(item)
    instruments: list[Instrument] = []
    for item in books:
        instrument = _instrument_from_book(item, exchange=exchange)
        if instrument is not None:
            instruments.append(instrument)
    return instruments


def _instrument_from_book(item: dict[str, Any], *, exchange: str) -> Instrument | None:
    symbol = item.get("symbol")
    market_id = _as_int(item.get("market_id"))
    price_decimals = _as_int(item.get("price_decimals"))
    size_decimals = _as_int(item.get("size_decimals"))
    if not isinstance(symbol, str) or not symbol:
        logger.warning("Skipping Lighter book without a symbol (market_id=%s)", market_id)
        return None
    if market_id is None or price_decimals is None or size_decimals is None:
        logger.warning("Skipping Lighter book %s because identity or decimals are missing", symbol)
        return None
    if price_decimals < 0 or size_decimals < 0:
        logger.warning("Skipping Lighter book %s because decimals are negative", symbol)
        return None
    min_base = _as_decimal(item.get("min_base_amount"))
    min_quote = _as_decimal(item.get("min_quote_amount"))
    if min_base is None or min_quote is None:
        logger.warning("Skipping Lighter book %s because minimum sizes are missing", symbol)
        return None
    market_config = item.get("market_config")
    hidden = bool(market_config.get("hidden")) if isinstance(market_config, dict) else False
    kind = item.get("market_type")
    status = item.get("status")
    return Instrument(
        exchange=exchange,
        symbol=symbol,
        market_id=market_id,
        kind=kind if isinstance(kind, str) and kind else "unknown",
        status=status if isinstance(status, str) and status else "unknown",
        base_asset_id=_as_int(item.get("base_asset_id")),
        quote_asset_id=_as_int(item.get("quote_asset_id")),
        price_decimals=price_decimals,
        size_decimals=size_decimals,
        min_base_amount=min_base,
        min_quote_amount=min_quote,
        last_trade_price=_as_decimal(item.get("last_trade_price")),
        daily_quote_volume=_as_decimal(item.get("daily_quote_token_volume")),
        daily_base_volume=_as_decimal(item.get("daily_base_token_volume")),
        daily_price_change=_as_decimal(item.get("daily_price_change")),
        hidden=hidden,
    )


def order_book_from_wire(order_book: object) -> IncomingOrderBook:
    """Map one Lighter ``order_book`` object onto the domain update.

    Price and size stay decimal strings on the wire. A size of zero is kept
    so the engine can remove that level. Continuity uses ``nonce`` and
    ``begin_nonce``. ``offset`` is not read.
    """

    if not isinstance(order_book, dict):
        return _book_problem("order book payload is missing")
    code, code_problem = _optional_int(order_book, "code")
    if code_problem is not None:
        return _book_problem(code_problem)
    nonce, nonce_problem = _optional_nonce(order_book, "nonce")
    if nonce_problem is not None:
        return _book_problem(nonce_problem)
    begin_nonce, begin_problem = _optional_nonce(order_book, "begin_nonce")
    if begin_problem is not None:
        return _book_problem(begin_problem)
    bids, bid_problem = _wire_levels(order_book.get("bids"), side="bids")
    if bid_problem is not None:
        return _book_problem(bid_problem)
    asks, ask_problem = _wire_levels(order_book.get("asks"), side="asks")
    if ask_problem is not None:
        return _book_problem(ask_problem)
    return IncomingOrderBook(
        nonce=nonce,
        begin_nonce=begin_nonce,
        code=code,
        bids=tuple(bids),
        asks=tuple(asks),
    )


def _book_problem(problem: str) -> IncomingOrderBook:
    return IncomingOrderBook(problem=problem)


def _wire_levels(raw: object, *, side: str) -> tuple[list[BookLevel], str | None]:
    if raw is None:
        return [], None
    if not isinstance(raw, list):
        return [], f"order book {side} are not a list"
    levels: list[BookLevel] = []
    for item in raw:
        if not isinstance(item, dict):
            return [], f"order book {side} level is not an object"
        try:
            price = parse_decimal(item.get("price"))
            size = parse_decimal(item.get("size"))
        except ValueError:
            return [], f"order book {side} level is invalid"
        if not price.is_finite() or not size.is_finite():
            return [], f"order book {side} level is invalid"
        levels.append(BookLevel(price=price, size=size))
    return levels, None


def _optional_int(payload: dict[str, Any], key: str) -> tuple[int | None, str | None]:
    if key not in payload or payload.get(key) is None:
        return None, None
    parsed = _as_int(payload.get(key))
    if parsed is None:
        return None, f"invalid {key}"
    return parsed, None


def _optional_nonce(payload: dict[str, Any], key: str) -> tuple[int | None, str | None]:
    if key not in payload or payload.get(key) is None:
        return None, None
    parsed = _as_nonce(payload.get(key))
    if parsed is None:
        return None, f"invalid {key}"
    return parsed, None


def _as_nonce(value: object) -> int | None:
    parsed = _as_int(value)
    if parsed is None or parsed < 0:
        return None
    return parsed


def _as_int(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal) and value == value.to_integral_value():
        return int(value)
    if isinstance(value, str) and value.strip():
        try:
            return int(value)
        except ValueError:
            return None
    return None


def _as_decimal(value: object) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return parse_decimal(value)
    except ValueError:
        return None
