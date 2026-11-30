"""Parse Lighter public WebSocket frames."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from app.domain.models import Candle
from app.domain.resolutions import RESOLUTION_MS
from app.providers.lighter.normalize import candle_from_wire

logger = logging.getLogger(__name__)

_CHANNEL = re.compile(r"^candle:(?P<market>\d+):(?P<resolution>[A-Za-z0-9]+)$")
_CANDLE_TYPES = {"subscribed/candle", "update/candle"}


@dataclass(frozen=True)
class ParsedStreamMessage:
    kind: str
    market_id: int | None = None
    resolution: str | None = None
    candles: tuple[Candle, ...] = ()
    detail: str | None = None


def parse_lighter_message(payload: object, *, exchange: str = "lighter") -> ParsedStreamMessage:
    if not isinstance(payload, dict):
        return ParsedStreamMessage(kind="ignored", detail="non-object")
    message_type = payload.get("type")
    if "error" in payload and not _is_data_type(message_type):
        return ParsedStreamMessage(kind="error", detail=_error_detail(payload.get("error")))
    if message_type == "connected":
        return ParsedStreamMessage(kind="connected")
    if message_type == "pong":
        return ParsedStreamMessage(kind="pong")
    if message_type not in _CANDLE_TYPES:
        detail = message_type if isinstance(message_type, str) else None
        return ParsedStreamMessage(kind="ignored", detail=detail)

    channel = payload.get("channel")
    if not isinstance(channel, str):
        return ParsedStreamMessage(kind="error", detail="Candle message is missing a channel")
    match = _CHANNEL.fullmatch(channel)
    if match is None:
        return ParsedStreamMessage(kind="ignored", detail=channel)
    resolution = match.group("resolution")
    if resolution not in RESOLUTION_MS:
        return ParsedStreamMessage(kind="ignored", detail=channel)
    market_id = int(match.group("market"))
    raw_candles = payload.get("candles")
    if not isinstance(raw_candles, list):
        return ParsedStreamMessage(kind="error", detail="Candle message is missing candles")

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


def _is_data_type(message_type: object) -> bool:
    return isinstance(message_type, str) and (
        message_type.startswith("subscribed/") or message_type.startswith("update/")
    )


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
