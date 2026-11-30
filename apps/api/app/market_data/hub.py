"""One Lighter WebSocket, fanned out to browser clients."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Any, Protocol

from websockets.asyncio.client import connect

from app.core.config import Settings
from app.core.decimals import loads_decimal
from app.domain.models import Candle
from app.providers.lighter.stream import candle_channel, parse_lighter_message

logger = logging.getLogger(__name__)


class ClientSocket(Protocol):
    async def send_text(self, data: str) -> None: ...


class LiveMarketHub:
    """Keeps a public Lighter stream and forwards candle updates.

    Each browser socket subscribes to one market and resolution. The upstream
    socket subscribes only to channels that still have listeners, and resubscribes
    after a disconnect.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._ws_url = settings.lighter_ws_url
        self._clients: dict[ClientSocket, tuple[int, str] | None] = {}
        self._channels: dict[tuple[int, str], set[ClientSocket]] = {}
        self._upstream: set[tuple[int, str]] = set()
        self._ws: Any = None
        self._state = "disconnected"
        self._last_error: str | None = None
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        self._lock = asyncio.Lock()
        self._upstream_lock = asyncio.Lock()
        self._ever_connected = False

    @property
    def state(self) -> str:
        return self._state

    @property
    def last_error(self) -> str | None:
        return self._last_error

    @property
    def subscription_count(self) -> int:
        return len(self._channels)

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="lighter-stream")

    async def stop(self) -> None:
        self._stop.set()
        ws = self._ws
        if ws is not None:
            with contextlib.suppress(Exception):
                await ws.close()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        self._state = "disconnected"

    async def attach(self, client: ClientSocket) -> None:
        async with self._lock:
            self._clients.setdefault(client, None)
        await self._send_client(client, self._status_payload())

    async def detach(self, client: ClientSocket) -> None:
        removed = False
        async with self._lock:
            if client in self._clients:
                self._clients.pop(client, None)
                self._remove_client(client)
                removed = True
        if removed:
            await self._sync_upstream()

    async def subscribe(self, client: ClientSocket, market_id: int, resolution: str) -> None:
        key = (market_id, resolution)
        async with self._lock:
            self._clients[client] = key
            self._remove_client(client)
            self._channels.setdefault(key, set()).add(client)
        await self._sync_upstream()
        await self._send_client(
            client,
            json.dumps(
                {
                    "type": "subscribed",
                    "exchange": "lighter",
                    "market_id": market_id,
                    "resolution": resolution,
                }
            ),
        )

    async def unsubscribe(self, client: ClientSocket) -> None:
        async with self._lock:
            if client in self._clients:
                self._clients[client] = None
                self._remove_client(client)
        await self._sync_upstream()

    async def _run(self) -> None:
        backoff = 1
        while not self._stop.is_set():
            self._state = "reconnecting" if self._ever_connected else "connecting"
            await self._broadcast_status()
            try:
                async with connect(
                    self._ws_url,
                    ping_interval=50,
                    ping_timeout=20,
                    open_timeout=10,
                    close_timeout=5,
                    max_size=2**20,
                ) as ws:
                    self._ws = ws
                    self._ever_connected = True
                    self._state = "connected"
                    self._last_error = None
                    async with self._lock:
                        self._upstream.clear()
                    backoff = 1
                    logger.info("Lighter stream connected")
                    await self._broadcast_status()
                    await self._sync_upstream()
                    async for raw in ws:
                        if self._stop.is_set():
                            break
                        await self._handle_raw(raw)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._last_error = connection_error_message(exc)
                if jurisdiction_block(exc) and "readonly=true" not in self._ws_url:
                    self._ws_url = with_readonly(self._ws_url)
                    logger.warning(
                        "Lighter refused the socket from this region; using the read-only URL"
                    )
                logger.warning("Lighter stream interrupted: %s", self._last_error)
            finally:
                self._ws = None
                async with self._lock:
                    self._upstream.clear()
            if self._stop.is_set():
                break
            self._state = "reconnecting"
            await self._broadcast_status()
            logger.info("Lighter stream reconnecting in %ss", backoff)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=backoff)
                break
            except TimeoutError:
                pass
            backoff = min(backoff * 2, 30)
        self._state = "disconnected"
        await self._broadcast_status()
        logger.info("Lighter stream stopped")

    async def _handle_raw(self, raw: str | bytes) -> None:
        if isinstance(raw, bytes):
            raw = raw.decode()
        try:
            payload = loads_decimal(raw)
        except ValueError:
            logger.warning("Lighter sent a frame that is not JSON")
            return
        try:
            parsed = parse_lighter_message(payload)
        except Exception:
            logger.exception("Failed to process a Lighter message")
            return
        if parsed.kind == "connected":
            logger.info("Lighter stream acknowledged the connection")
            return
        if parsed.kind == "error":
            logger.warning("Lighter stream error: %s", parsed.detail)
            await self._broadcast(
                {"type": "error", "message": parsed.detail or "Lighter stream error"}
            )
            return
        if parsed.kind != "candle" or parsed.market_id is None or parsed.resolution is None:
            logger.debug("Ignoring Lighter message %s", parsed.detail or parsed.kind)
            return
        async with self._lock:
            targets = list(self._channels.get((parsed.market_id, parsed.resolution), ()))
        for candle in parsed.candles:
            text = _candle_payload(candle)
            for client in targets:
                await self._send_client(client, text)

    async def _sync_upstream(self) -> None:
        async with self._upstream_lock:
            async with self._lock:
                ws = self._ws
                desired = set(self._channels)
                current = set(self._upstream)
            if ws is None:
                return
            for key in sorted(current - desired):
                if not await self._send_upstream(ws, "unsubscribe", key):
                    return
                async with self._lock:
                    self._upstream.discard(key)
            for key in sorted(desired - current):
                if not await self._send_upstream(ws, "subscribe", key):
                    return
                async with self._lock:
                    if key in self._channels:
                        self._upstream.add(key)

    async def _send_upstream(self, ws: Any, action: str, key: tuple[int, str]) -> bool:
        market_id, resolution = key
        channel = candle_channel(market_id, resolution)
        try:
            await ws.send(json.dumps({"type": action, "channel": channel}))
        except Exception:
            logger.warning("Failed to %s Lighter channel %s", action, channel, exc_info=True)
            return False
        logger.info("Lighter %s %s", action, channel)
        return True

    def _remove_client(self, client: ClientSocket) -> None:
        for key, clients in list(self._channels.items()):
            clients.discard(client)
            if not clients:
                del self._channels[key]

    async def _broadcast_status(self) -> None:
        await self._broadcast(self._status_body())

    def _status_payload(self) -> str:
        return json.dumps(self._status_body())

    def _status_body(self) -> dict[str, str | None]:
        return {"type": "status", "connection": self._state, "detail": self._last_error}

    async def _broadcast(self, payload: dict[str, Any]) -> None:
        text = json.dumps(payload)
        async with self._lock:
            clients = list(self._clients)
        for client in clients:
            await self._send_client(client, text)

    async def _send_client(self, client: ClientSocket, text: str) -> None:
        try:
            await client.send_text(text)
        except Exception:
            logger.info("Dropping a frontend client after a send failure")
            await self.detach(client)


def _candle_payload(candle: Candle) -> str:
    return json.dumps({"type": "candle", "candle": candle.model_dump(mode="json")})


def with_readonly(url: str) -> str:
    if "readonly=true" in url:
        return url
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}readonly=true"


def connection_error_message(exc: Exception) -> str:
    payload = _error_payload(exc)
    if isinstance(payload, dict):
        message = payload.get("message")
        if isinstance(message, str) and message:
            return message
    return str(exc)


def jurisdiction_block(exc: Exception) -> bool:
    payload = _error_payload(exc)
    if isinstance(payload, dict) and payload.get("code") == 20558:
        return True
    return "restricted jurisdiction" in connection_error_message(exc).lower()


def _error_payload(exc: Exception) -> object | None:
    response = getattr(exc, "response", None)
    raw = getattr(response, "body", b"") if response is not None else b""
    if isinstance(raw, str):
        text = raw
    elif isinstance(raw, (bytes, bytearray)):
        text = raw.decode(errors="replace")
    else:
        return None
    if not text:
        return None
    try:
        parsed: object = json.loads(text)
    except ValueError:
        return None
    return parsed
