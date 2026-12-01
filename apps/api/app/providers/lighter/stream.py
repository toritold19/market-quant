"""Parse Lighter public WebSocket frames."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from app.domain.models import Candle
from app.domain.order_book import IncomingOrderBook
from app.domain.resolutions import RESOLUTION_MS
from app.domain.trades import Trade
from app.providers.lighter.normalize import candle_from_wire, order_book_from_wire, trades_from_wire

logger = logging.getLogger(__name__)

_RESPONSE_CHANNEL = re.compile(r"^candle:(?P<market>\d+):(?P<resolution>[A-Za-z0-9]+)$")
_REQUEST_CHANNEL = re.compile(r"^candle/(?P<market>\d+)/(?P<resolution>[A-Za-z0-9]+)$")
_ORDER_BOOK_RESPONSE = re.compile(r"^order_book:(?P<market>\d+)$")
_ORDER_BOOK_REQUEST = re.compile(r"^order_book/(?P<market>\d+)$")
_TRADE_RESPONSE = re.compile(r"^trade:(?P<market>\d+)$")
_TRADE_REQUEST = re.compile(r"^trade/(?P<market>\d+)$")
_CANDLE_TYPES = {"subscribed/candle", "update/candle"}
_ORDER_BOOK_TYPES = {"subscribed/order_book", "update/order_book"}
_TRADE_TYPES = {"subscribed/trade", "update/trade"}
_MILLIS_MIN = 1_000_000_000_000


@dataclass(frozen=True)
class ParsedStreamMessage:
    kind: str
    market_id: int | None = None
    resolution: str | None = None
    candles: tuple[Candle, ...] = ()
    order_book: IncomingOrderBook | None = None
    trades: tuple[Trade, ...] = ()
    observed_at_ms: int | None = None
    stream: str | None = None
    detail: str | None = None


def parse_lighter_message(payload: object, *, exchange: str = "lighter") -> ParsedStreamMessage:
    if not isinstance(payload, dict):
        return ParsedStreamMessage(kind="ignored", detail="non-object")
    message_type = payload.get("type")
    if "error" in payload and not _is_data_type(message_type):
        stream, market_id, resolution = _error_identity(payload)
        return ParsedStreamMessage(
            kind="error",
            detail=_error_detail(payload.get("error")),
            market_id=market_id,
            resolution=resolution,
            stream=stream,
        )
    if message_type == "connected":
        return ParsedStreamMessage(kind="connected")
    if message_type == "pong":
        return ParsedStreamMessage(kind="pong")
    if message_type in _ORDER_BOOK_TYPES:
        return _parse_order_book(payload, message_type)
    if message_type in _TRADE_TYPES:
        return _parse_trade(payload, message_type, exchange=exchange)
    if message_type not in _CANDLE_TYPES:
        detail = message_type if isinstance(message_type, str) else None
        return ParsedStreamMessage(kind="ignored", detail=detail)

    identity = _response_identity(payload.get("channel"))
    if identity is None:
        channel = payload.get("channel")
        detail = channel if isinstance(channel, str) else "Candle message is missing a channel"
        if not isinstance(channel, str):
            return ParsedStreamMessage(kind="error", detail="Candle message is missing a channel")
        return ParsedStreamMessage(kind="ignored", detail=detail)
    market_id, resolution = identity
    raw_candles = payload.get("candles")
    candles = _candles_from_list(
        raw_candles,
        exchange=exchange,
        market_id=market_id,
        resolution=resolution,
        channel=payload.get("channel"),
    )
    if message_type == "subscribed/candle":
        # ``subscribed/candle`` is the acknowledgement even when the snapshot
        # has no usable candles. An update does not acknowledge a subscription.
        if raw_candles is not None and not isinstance(raw_candles, list):
            return ParsedStreamMessage(
                kind="error",
                detail="Candle message is missing candles",
                market_id=market_id,
                resolution=resolution,
            )
        return ParsedStreamMessage(
            kind="subscribed",
            market_id=market_id,
            resolution=resolution,
            candles=tuple(candles),
        )
    if not isinstance(raw_candles, list):
        return ParsedStreamMessage(
            kind="error",
            detail="Candle message is missing candles",
            market_id=market_id,
            resolution=resolution,
        )
    if not candles:
        return ParsedStreamMessage(kind="ignored", market_id=market_id, resolution=resolution)
    return ParsedStreamMessage(
        kind="candle",
        market_id=market_id,
        resolution=resolution,
        candles=tuple(candles),
    )


def candle_channel(market_id: int, resolution: str) -> str:
    return f"candle/{market_id}/{resolution}"


def order_book_channel(market_id: int) -> str:
    return f"order_book/{market_id}"


def trade_channel(market_id: int) -> str:
    return f"trade/{market_id}"


def _parse_order_book(payload: dict[str, Any], message_type: object) -> ParsedStreamMessage:
    """``subscribed/order_book`` is the acknowledgement and the full snapshot.

    ``update/order_book`` is a batch of level changes. It does not acknowledge
    the subscription. The response channel uses a colon, for example
    ``order_book:0``.
    """

    market_id = _order_book_market(payload.get("channel"))
    if market_id is None:
        channel = payload.get("channel")
        if not isinstance(channel, str):
            return ParsedStreamMessage(
                kind="error",
                detail="Order book message is missing a channel",
            )
        return ParsedStreamMessage(kind="ignored", detail=channel)
    incoming = order_book_from_wire(payload.get("order_book"))
    kind = "order_book_snapshot" if message_type == "subscribed/order_book" else "order_book_update"
    return ParsedStreamMessage(
        kind=kind,
        market_id=market_id,
        order_book=incoming,
        observed_at_ms=_envelope_millis(payload.get("timestamp")),
        stream="order_book",
    )


def _parse_trade(
    payload: dict[str, Any],
    message_type: object,
    *,
    exchange: str,
) -> ParsedStreamMessage:
    """``subscribed/trade`` acknowledges the channel. ``update/trade`` is the documented batch.

    The published trade example uses ``update/trade``. The message envelope also
    defines ``subscribed/<channel>`` as the snapshot acknowledgement, so both
    are accepted. Trades are additive. Neither message replaces history.
    """

    market_id = _trade_market(payload.get("channel"))
    if market_id is None:
        channel = payload.get("channel")
        if not isinstance(channel, str):
            return ParsedStreamMessage(kind="error", detail="Trade message is missing a channel")
        return ParsedStreamMessage(kind="ignored", detail=channel)
    trades, problem = trades_from_wire(payload, exchange=exchange, market_id=market_id)
    kind = "trade_snapshot" if message_type == "subscribed/trade" else "trade_update"
    return ParsedStreamMessage(
        kind=kind,
        market_id=market_id,
        trades=trades,
        observed_at_ms=_envelope_millis(payload.get("timestamp")),
        stream="trade",
        detail=problem,
    )


def _trade_market(channel: object) -> int | None:
    if not isinstance(channel, str):
        return None
    match = _TRADE_RESPONSE.fullmatch(channel)
    if match is None:
        return None
    return int(match.group("market"))


def _envelope_millis(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < _MILLIS_MIN:
        return None
    return value


def _order_book_market(channel: object) -> int | None:
    if not isinstance(channel, str):
        return None
    match = _ORDER_BOOK_RESPONSE.fullmatch(channel)
    if match is None:
        return None
    return int(match.group("market"))


def _is_data_type(message_type: object) -> bool:
    return isinstance(message_type, str) and (
        message_type.startswith("subscribed/") or message_type.startswith("update/")
    )


def _response_identity(channel: object) -> tuple[int, str] | None:
    if not isinstance(channel, str):
        return None
    match = _RESPONSE_CHANNEL.fullmatch(channel)
    if match is None:
        return None
    resolution = match.group("resolution")
    if resolution not in RESOLUTION_MS:
        return None
    return int(match.group("market")), resolution


def _error_identity(payload: dict[str, Any]) -> tuple[str | None, int | None, str | None]:
    """Use a channel echoed on an error when one is present.

    The docs say an error may carry an id for the request. They do not define
    a channel field. When a candle or order book channel is present, in either
    the colon response form or the slash request form, it identifies the
    subscription. The result is ``(stream, market_id, resolution)``.
    """

    candidates: list[object] = [payload.get("channel")]
    error = payload.get("error")
    if isinstance(error, dict):
        candidates.append(error.get("channel"))
    for candidate in candidates:
        if not isinstance(candidate, str):
            continue
        book = _ORDER_BOOK_RESPONSE.fullmatch(candidate) or _ORDER_BOOK_REQUEST.fullmatch(candidate)
        if book is not None:
            return "order_book", int(book.group("market")), None
        trade = _TRADE_RESPONSE.fullmatch(candidate) or _TRADE_REQUEST.fullmatch(candidate)
        if trade is not None:
            return "trade", int(trade.group("market")), None
        match = _RESPONSE_CHANNEL.fullmatch(candidate) or _REQUEST_CHANNEL.fullmatch(candidate)
        if match is None:
            continue
        resolution = match.group("resolution")
        if resolution not in RESOLUTION_MS:
            continue
        return "candle", int(match.group("market")), resolution
    return None, None, None


def _candles_from_list(
    raw_candles: object,
    *,
    exchange: str,
    market_id: int,
    resolution: str,
    channel: object,
) -> list[Candle]:
    if not isinstance(raw_candles, list):
        return []
    candles: list[Candle] = []
    for item in raw_candles:
        if not isinstance(item, dict):
            logger.warning("Skipping a non-object candle on %s", channel)
            continue
        candle = candle_from_wire(
            item,
            exchange=exchange,
            market_id=market_id,
            resolution=resolution,
        )
        if candle is not None:
            candles.append(candle)
    candles.sort(key=lambda candle: candle.open_time_ms)
    return candles


def _error_detail(error: object) -> str:
    if isinstance(error, dict):
        message = error.get("message")
        code = error.get("code")
        if isinstance(message, str) and message:
            return message
        if code is not None:
            return f"Lighter stream error {code}"
    if isinstance(error, str) and error:
        return error
    return "Lighter stream returned an error"
