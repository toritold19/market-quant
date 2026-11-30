"""Parse Lighter public WebSocket frames."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from app.domain.models import Candle
from app.domain.resolutions import RESOLUTION_MS
from app.providers.lighter.normalize import candle_from_wire

logger = logging.getLogger(__name__)

_RESPONSE_CHANNEL = re.compile(r"^candle:(?P<market>\d+):(?P<resolution>[A-Za-z0-9]+)$")
_REQUEST_CHANNEL = re.compile(r"^candle/(?P<market>\d+)/(?P<resolution>[A-Za-z0-9]+)$")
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
        market_id, resolution = _error_identity(payload)
        return ParsedStreamMessage(
            kind="error",
            detail=_error_detail(payload.get("error")),
            market_id=market_id,
            resolution=resolution,
        )
    if message_type == "connected":
        return ParsedStreamMessage(kind="connected")
    if message_type == "pong":
        return ParsedStreamMessage(kind="pong")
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


def _error_identity(payload: dict[str, Any]) -> tuple[int | None, str | None]:
    """Use a channel echoed on an error when one is present.

    The docs say an error may carry an id for the request. They do not define
    a channel field. When a candle channel is present, in either the colon
    response form or the slash request form, it identifies the subscription.
    """

    candidates: list[object] = [payload.get("channel")]
    error = payload.get("error")
    if isinstance(error, dict):
        candidates.append(error.get("channel"))
    for candidate in candidates:
        if not isinstance(candidate, str):
            continue
        match = _RESPONSE_CHANNEL.fullmatch(candidate) or _REQUEST_CHANNEL.fullmatch(candidate)
        if match is None:
            continue
        resolution = match.group("resolution")
        if resolution not in RESOLUTION_MS:
            continue
        return int(match.group("market")), resolution
    return None, None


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
