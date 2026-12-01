"""One Lighter WebSocket, fanned out to browser clients."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Any, Protocol

from websockets.asyncio.client import connect

from app.core.config import Settings
from app.core.decimals import loads_decimal
from app.domain.models import Candle
from app.market_data.subscriptions import ChannelKey, UpstreamBook
from app.providers.lighter.stream import candle_channel, parse_lighter_message

logger = logging.getLogger(__name__)

CLIENT_QUEUE_LIMIT = 32
ConnectFn = Callable[[str], AbstractAsyncContextManager[Any]]


class ClientSocket(Protocol):
    async def send_text(self, data: str) -> None: ...


class _Outbox:
    """Bounded queue drained by one task so a slow socket cannot stall the fan-out."""

    def __init__(self, limit: int) -> None:
        self.queue: asyncio.Queue[str] = asyncio.Queue(maxsize=limit)
        self.task: asyncio.Task[None] | None = None
        self.dropped = 0

    def offer(self, text: str) -> None:
        if self.queue.full():
            try:
                self.queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
            self.dropped += 1
        try:
            self.queue.put_nowait(text)
        except asyncio.QueueFull:
            self.dropped += 1


class LiveMarketHub:
    """Keeps a public Lighter stream and forwards candle updates.

    Each browser socket subscribes to one market and resolution. Upstream
    channels are tracked as desired, sent, confirmed, or pending unsubscribe.
    A channel is confirmed only after ``subscribed/candle``. Each browser
    connection has its own bounded send queue.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        connector: ConnectFn | None = None,
        reconnect_backoff: float = 1.0,
    ) -> None:
        self._settings = settings
        self._ws_url = settings.lighter_ws_url
        self._connect = connector or _default_connect
        self._reconnect_backoff = reconnect_backoff
        self._clients: dict[ClientSocket, ChannelKey | None] = {}
        self._outboxes: dict[ClientSocket, _Outbox] = {}
        self._channels: dict[ChannelKey, set[ClientSocket]] = {}
        self._book = UpstreamBook()
        self._ws: Any = None
        self._generation = 0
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

    @property
    def confirmed_subscription_count(self) -> int:
        return len(self._book.confirmed)

    @property
    def confirmed_channels(self) -> set[ChannelKey]:
        return set(self._book.confirmed)

    @property
    def failed_channels(self) -> set[ChannelKey]:
        return set(self._book.failed)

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
        async with self._lock:
            outboxes = list(self._outboxes.values())
            self._outboxes.clear()
            self._clients.clear()
            self._channels.clear()
        for outbox in outboxes:
            if outbox.task is not None:
                outbox.task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await outbox.task
        self._state = "disconnected"

    async def attach(self, client: ClientSocket) -> None:
        async with self._lock:
            if client in self._outboxes:
                return
            self._clients[client] = None
            outbox = _Outbox(CLIENT_QUEUE_LIMIT)
            self._outboxes[client] = outbox
            outbox.task = asyncio.create_task(
                self._send_loop(client, outbox),
                name="client-send",
            )
            outbox.offer(self._status_payload())

    async def detach(self, client: ClientSocket) -> None:
        await self._drop_client(client)

    async def subscribe(
        self,
        client: ClientSocket,
        exchange: str,
        market_id: int,
        resolution: str,
    ) -> None:
        key = ChannelKey(exchange, market_id, resolution)
        async with self._lock:
            if client not in self._clients:
                return
            self._clients[client] = key
            self._remove_client(client)
            self._channels.setdefault(key, set()).add(client)
            self._book.failed.discard(key)
        await self._sync_upstream()

    async def unsubscribe(self, client: ClientSocket) -> None:
        async with self._lock:
            if client in self._clients:
                self._clients[client] = None
                self._remove_client(client)
        await self._sync_upstream()

    async def _run(self) -> None:
        backoff = self._reconnect_backoff
        while not self._stop.is_set():
            self._state = "reconnecting" if self._ever_connected else "connecting"
            await self._broadcast_status()
            ws: Any = None
            try:
                async with self._connect(self._ws_url) as ws:
                    async with self._lock:
                        self._generation += 1
                        self._book.reset_connection()
                        self._ws = ws
                    self._ever_connected = True
                    self._state = "connected"
                    self._last_error = None
                    backoff = self._reconnect_backoff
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
                async with self._lock:
                    if self._ws is ws:
                        self._ws = None
                    self._book.reset_connection()
                    self._generation += 1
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
            await self._handle_upstream_error(parsed.market_id, parsed.resolution, parsed.detail)
            return
        if parsed.market_id is None or parsed.resolution is None:
            logger.debug("Ignoring Lighter message %s", parsed.detail or parsed.kind)
            return
        key = ChannelKey("lighter", parsed.market_id, parsed.resolution)
        if parsed.kind == "subscribed":
            await self._handle_subscribed(key, parsed.candles)
            return
        if parsed.kind != "candle":
            logger.debug("Ignoring Lighter message %s", parsed.detail or parsed.kind)
            return
        async with self._lock:
            if key not in self._book.confirmed:
                return
            targets = list(self._channels.get(key, ()))
        self._offer_candle(targets, parsed.candles)

    async def _handle_subscribed(self, key: ChannelKey, candles: tuple[Candle, ...]) -> None:
        async with self._lock:
            if key in self._channels and key in self._book.sent:
                self._book.confirm(key)
                targets = list(self._channels.get(key, ()))
                unexpected = False
            elif key not in self._channels:
                self._book.note_subscribe_sent(key)
                unexpected = True
                targets = []
            else:
                unexpected = False
                targets = []
        if unexpected:
            logger.info("Lighter acknowledged %s after it was no longer desired", key)
            await self._sync_upstream()
            return
        if not targets:
            return
        logger.info("Lighter confirmed %s", candle_channel(key.market_id, key.resolution))
        notice = json.dumps(
            {
                "type": "subscribed",
                "exchange": key.exchange,
                "market_id": key.market_id,
                "resolution": key.resolution,
            }
        )
        for client in targets:
            self._offer(client, notice)
        self._offer_candle(targets, candles)

    async def _handle_upstream_error(
        self,
        market_id: int | None,
        resolution: str | None,
        detail: str | None,
    ) -> None:
        message = detail or "Lighter stream error"
        async with self._lock:
            key: ChannelKey | None = None
            if market_id is not None and resolution is not None:
                key = ChannelKey("lighter", market_id, resolution)
            else:
                key = self._book.sole_unacked()
            targets: list[ClientSocket]
            if key is None:
                logger.warning("Lighter stream error: %s", message)
                targets = list(self._clients)
            else:
                desired = key in self._channels
                self._book.fail(key, desired=desired)
                targets = list(self._channels.get(key, ())) if desired else []
                logger.warning("Lighter subscription failed for %s: %s", key, message)
        text = json.dumps({"type": "error", "message": message})
        for client in targets:
            self._offer(client, text)

    async def _sync_upstream(self) -> None:
        async with self._upstream_lock:
            async with self._lock:
                ws = self._ws
                generation = self._generation
                desired = set(self._channels)
                actions = self._book.actions(desired)
            if ws is None:
                return
            for action, key in actions:
                if not await self._send_upstream(ws, action, key):
                    return
                async with self._lock:
                    if self._ws is not ws or self._generation != generation:
                        return
                    if action == "subscribe":
                        self._book.note_subscribe_sent(key)
                    else:
                        self._book.note_unsubscribe_sent(key)

    async def _send_upstream(self, ws: Any, action: str, key: ChannelKey) -> bool:
        channel = candle_channel(key.market_id, key.resolution)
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

    async def _drop_client(self, client: ClientSocket) -> None:
        async with self._lock:
            existed = client in self._clients or client in self._outboxes
            self._clients.pop(client, None)
            self._remove_client(client)
            outbox = self._outboxes.pop(client, None)
        if not existed:
            return
        task = None if outbox is None else outbox.task
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await self._sync_upstream()

    async def _send_loop(self, client: ClientSocket, outbox: _Outbox) -> None:
        try:
            while True:
                text = await outbox.queue.get()
                await client.send_text(text)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.info("Dropping a frontend client after a send failure")
            await self._drop_client(client)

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
            self._offer(client, text)

    def _offer(self, client: ClientSocket, text: str) -> None:
        outbox = self._outboxes.get(client)
        if outbox is not None:
            outbox.offer(text)

    def _offer_candle(self, targets: list[ClientSocket], candles: tuple[Candle, ...]) -> None:
        for candle in candles:
            text = _candle_payload(candle)
            for client in targets:
                self._offer(client, text)


def _default_connect(url: str) -> AbstractAsyncContextManager[Any]:
    return connect(
        url,
        ping_interval=50,
        ping_timeout=20,
        open_timeout=10,
        close_timeout=5,
        max_size=2**20,
    )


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
