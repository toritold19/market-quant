"""One Lighter WebSocket, fanned out to browser clients."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Any, Protocol

from websockets.asyncio.client import connect

from app.core.config import Settings
from app.core.decimals import loads_decimal
from app.domain.flow import MarketFlow, MarketFlowState
from app.domain.models import Candle
from app.domain.order_book import BookStatus, OrderBookEngine, OrderBookView
from app.domain.resolutions import RESOLUTION_MS
from app.market_data.subscriptions import ChannelKey, OrderBookKey, TradeKey, UpstreamBook
from app.providers.lighter.stream import (
    ParsedStreamMessage,
    candle_channel,
    order_book_channel,
    parse_lighter_message,
    trade_channel,
)

logger = logging.getLogger(__name__)

CLIENT_QUEUE_LIMIT = 32
ConnectFn = Callable[[str], AbstractAsyncContextManager[Any]]


class ClientSocket(Protocol):
    async def send_text(self, data: str) -> None: ...


class _Outbox:
    """Bounded queue drained by one task so a slow socket cannot stall the fan-out.

    Candle, status, and error messages use the queue. A full queue drops the
    oldest of those messages. Order book state does not: each client keeps
    only the latest full book, so a dropped candle cannot discard an
    invalidation or leave a stale live book in front of a newer one.
    """

    def __init__(self, limit: int) -> None:
        self.queue: asyncio.Queue[str] = asyncio.Queue(maxsize=limit)
        self.task: asyncio.Task[None] | None = None
        self.dropped = 0
        self.book_text: str | None = None
        self.book_version = 0
        self.flow_text: str | None = None
        self.flow_version = 0
        self.wake = asyncio.Event()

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
        self.wake.set()

    def offer_book(self, text: str) -> None:
        self.book_text = text
        self.book_version += 1
        self.wake.set()

    def offer_flow(self, text: str) -> None:
        self.flow_text = text
        self.flow_version += 1
        self.wake.set()


class LiveMarketHub:
    """Keeps a public Lighter stream and forwards candles and the order book.

    Each browser socket subscribes to one market and resolution. That selection
    also subscribes to the market's order book. Upstream channels are tracked
    as desired, sent, confirmed, or pending unsubscribe. A candle channel is
    confirmed only after ``subscribed/candle``. An order book channel is
    confirmed only after ``subscribed/order_book``. Each browser connection has
    its own bounded send queue, plus one slot for the latest order book state.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        connector: ConnectFn | None = None,
        reconnect_backoff: float = 1.0,
        clock: Callable[[], int] | None = None,
        flow_refresh_seconds: float | None = 1.0,
    ) -> None:
        self._settings = settings
        self._ws_url = settings.lighter_ws_url
        self._connect = connector or _default_connect
        self._reconnect_backoff = reconnect_backoff
        self._clock = clock or _system_ms
        self._flow_refresh_seconds = flow_refresh_seconds
        self._clients: dict[ClientSocket, ChannelKey | None] = {}
        self._outboxes: dict[ClientSocket, _Outbox] = {}
        self._channels: dict[ChannelKey, set[ClientSocket]] = {}
        self._order_channels: dict[OrderBookKey, set[ClientSocket]] = {}
        self._trade_channels: dict[TradeKey, set[ClientSocket]] = {}
        self._engines: dict[OrderBookKey, OrderBookEngine] = {}
        self._flows: dict[TradeKey, MarketFlowState] = {}
        self._book: UpstreamBook[ChannelKey] = UpstreamBook()
        self._order_upstream: UpstreamBook[OrderBookKey] = UpstreamBook()
        self._trade_upstream: UpstreamBook[TradeKey] = UpstreamBook()
        self._ws: Any = None
        self._generation = 0
        self._state = "disconnected"
        self._last_error: str | None = None
        self._task: asyncio.Task[None] | None = None
        self._flow_task: asyncio.Task[None] | None = None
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
        return len(self._channels) + len(self._order_channels) + len(self._trade_channels)

    @property
    def confirmed_subscription_count(self) -> int:
        return (
            len(self._book.confirmed)
            + len(self._order_upstream.confirmed)
            + len(self._trade_upstream.confirmed)
        )

    @property
    def confirmed_channels(self) -> set[ChannelKey]:
        return set(self._book.confirmed)

    @property
    def failed_channels(self) -> set[ChannelKey]:
        return set(self._book.failed)

    @property
    def confirmed_order_books(self) -> set[OrderBookKey]:
        return set(self._order_upstream.confirmed)

    @property
    def failed_order_books(self) -> set[OrderBookKey]:
        return set(self._order_upstream.failed)

    def order_book_view(self, exchange: str, market_id: int) -> OrderBookView | None:
        engine = self._engines.get(OrderBookKey(exchange, market_id))
        if engine is None:
            return None
        return engine.view()

    @property
    def confirmed_trades(self) -> set[TradeKey]:
        return set(self._trade_upstream.confirmed)

    @property
    def failed_trades(self) -> set[TradeKey]:
        return set(self._trade_upstream.failed)

    def market_flow(self, exchange: str, market_id: int, period_ms: int) -> MarketFlow | None:
        flow = self._flows.get(TradeKey(exchange, market_id))
        if flow is None:
            return None
        book = self.order_book_view(exchange, market_id)
        return flow.view(book, self._now(), period_ms)

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="lighter-stream")
            if self._flow_refresh_seconds is not None:
                self._flow_task = asyncio.create_task(self._refresh_flows(), name="flow-refresh")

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
        if self._flow_task is not None:
            self._flow_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._flow_task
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
        book_key = OrderBookKey(exchange, market_id)
        trade_key = TradeKey(exchange, market_id)
        view: OrderBookView | None = None
        flow_view: MarketFlow | None = None
        candle_confirmed = False
        async with self._lock:
            if client not in self._clients:
                return
            self._clients[client] = key
            self._remove_client(client)
            self._channels.setdefault(key, set()).add(client)
            self._book.failed.discard(key)
            self._order_channels.setdefault(book_key, set()).add(client)
            self._order_upstream.failed.discard(book_key)
            self._trade_channels.setdefault(trade_key, set()).add(client)
            self._trade_upstream.failed.discard(trade_key)
            engine = self._engines.get(book_key)
            if engine is None:
                engine = OrderBookEngine(exchange, market_id)
                if self._ws is None:
                    engine.disconnect()
                self._engines[book_key] = engine
            view = engine.view()
            flow = self._flows.get(trade_key)
            if flow is None:
                flow = MarketFlowState(exchange, market_id)
                if self._ws is None:
                    flow.trades.disconnect(self._now())
                self._flows[trade_key] = flow
            period_ms = RESOLUTION_MS.get(key.resolution)
            flow_view = flow.view(view, self._now(), period_ms) if period_ms is not None else None
            candle_confirmed = key in self._book.confirmed
        if candle_confirmed:
            self._offer(
                client,
                json.dumps(
                    {
                        "type": "subscribed",
                        "exchange": key.exchange,
                        "market_id": key.market_id,
                        "resolution": key.resolution,
                    }
                ),
            )
        if view is not None:
            self._offer_book([client], view)
        if flow_view is not None:
            self._offer_flow([client], flow_view)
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
                    self._order_upstream.reset_connection()
                    self._trade_upstream.reset_connection()
                    self._generation += 1
                    disconnected = _disconnected_books(self._engines, self._order_channels)
                    for flow in self._flows.values():
                        flow.trades.disconnect(self._now())
                    stale_flows = [
                        item
                        for key in self._flows
                        for item in self._flow_snapshots(key)
                    ]
                self._publish_books(disconnected)
                self._publish_flows(stale_flows)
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
            await self._handle_upstream_error(parsed)
            return
        if parsed.kind in {"order_book_snapshot", "order_book_update"}:
            await self._handle_order_book(parsed)
            return
        if parsed.kind in {"trade_snapshot", "trade_update"}:
            await self._handle_trade(parsed)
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

    async def _handle_order_book(self, parsed: ParsedStreamMessage) -> None:
        if parsed.market_id is None or parsed.order_book is None:
            return
        key = OrderBookKey("lighter", parsed.market_id)
        needs_resync = False
        reason = parsed.order_book.problem
        unexpected = False
        view: OrderBookView | None = None
        targets: list[ClientSocket] = []
        async with self._lock:
            engine = self._engines.get(key)
            desired = key in self._order_channels
            if parsed.kind == "order_book_snapshot":
                if not desired:
                    if key not in self._order_upstream.sent:
                        self._order_upstream.note_subscribe_sent(key)
                    unexpected = True
                elif key in self._order_upstream.sent or key in self._order_upstream.confirmed:
                    unexpected = False
                else:
                    return
            else:
                unexpected = False
                if key not in self._order_upstream.confirmed or engine is None:
                    return
            if unexpected:
                targets = []
                view = None
            elif engine is None:
                return
            elif parsed.kind == "order_book_snapshot":
                result = engine.apply_snapshot(parsed.order_book)
                if result == "applied":
                    self._order_upstream.confirm(key)
                elif result == "invalid":
                    needs_resync = True
                    reason = engine.view().detail
                view = engine.view()
                targets = list(self._order_channels.get(key, ()))
            else:
                result = engine.apply_update(parsed.order_book)
                if result == "ignored":
                    return
                if result == "invalid":
                    needs_resync = True
                    reason = engine.view().detail
                view = engine.view()
                targets = list(self._order_channels.get(key, ()))
        if unexpected:
            logger.info("Lighter acknowledged %s after it was no longer desired", key)
            await self._sync_upstream()
            return
        if view is not None:
            self._offer_book(targets, view)
            await self._emit_flow(
                TradeKey(key.exchange, key.market_id),
                book_timestamp_ms=parsed.observed_at_ms,
            )
        if needs_resync:
            await self._recover_order_book(key, reason or "order book invalidated")

    async def _handle_trade(self, parsed: ParsedStreamMessage) -> None:
        """Ingest a trade batch. An update can confirm the channel.

        The published trade payload is ``update/trade``. ``subscribed/trade``
        also confirms it. Prints are deduplicated by id, so a snapshot that
        repeats an earlier update is not counted twice.
        """

        if parsed.market_id is None:
            return
        key = TradeKey("lighter", parsed.market_id)
        unexpected = False
        items: list[tuple[list[ClientSocket], MarketFlow]] = []
        async with self._lock:
            flow = self._flows.get(key)
            desired = key in self._trade_channels
            if parsed.kind == "trade_snapshot" and not desired:
                if key not in self._trade_upstream.sent:
                    self._trade_upstream.note_subscribe_sent(key)
                unexpected = True
            elif not desired or flow is None:
                return
            elif (
                key not in self._trade_upstream.sent
                and key not in self._trade_upstream.confirmed
            ):
                return
            elif parsed.detail:
                logger.warning("Ignoring a malformed trade frame for %s: %s", key, parsed.detail)
                return
            else:
                self._trade_upstream.confirm(key)
                flow.trades.confirm(self._now())
                flow.trades.accept(parsed.trades)
                items = self._flow_snapshots(key)
        if unexpected:
            logger.info("Lighter acknowledged %s after it was no longer desired", key)
            await self._sync_upstream()
            return
        self._publish_flows(items)

    async def _recover_order_book(self, key: OrderBookKey, reason: str) -> None:
        """Drop the live book, then unsubscribe and subscribe for a new snapshot.

        Lighter sends a fresh snapshot only after a new subscription. The book
        stays unpublished as live until that snapshot applies.
        """

        async with self._lock:
            engine = self._engines.get(key)
            if engine is None or key not in self._order_channels:
                return
            if engine.status != BookStatus.INVALID:
                engine.invalidate(reason)
            invalid_view = engine.view()
            invalid_targets = list(self._order_channels.get(key, ()))
        self._offer_book(invalid_targets, invalid_view)
        await self._emit_flow(TradeKey(key.exchange, key.market_id))

        async with self._upstream_lock:
            async with self._lock:
                engine = self._engines.get(key)
                if engine is None or key not in self._order_channels:
                    return
                engine.begin_resync(reason)
                resync_view = engine.view()
                resync_targets = list(self._order_channels.get(key, ()))
                ws = self._ws
                generation = self._generation
            self._offer_book(resync_targets, resync_view)
            await self._emit_flow(TradeKey(key.exchange, key.market_id))
            if ws is None:
                return
            if not await self._send_upstream(ws, "unsubscribe", key):
                return
            async with self._lock:
                if self._ws is not ws or self._generation != generation:
                    return
                if key not in self._order_channels:
                    return
                self._order_upstream.note_unsubscribe_sent(key)
            if not await self._send_upstream(ws, "subscribe", key):
                return
            async with self._lock:
                if self._ws is not ws or self._generation != generation:
                    return
                if key not in self._order_channels:
                    return
                self._order_upstream.note_subscribe_sent(key)

    async def _handle_upstream_error(self, parsed: ParsedStreamMessage) -> None:
        message = parsed.detail or "Lighter stream error"
        book_views: list[tuple[list[ClientSocket], OrderBookView]] = []
        flow_views: list[tuple[list[ClientSocket], MarketFlow]] = []
        async with self._lock:
            candle_key, book_key, trade_key = _error_keys(
                self._book,
                self._order_upstream,
                self._trade_upstream,
                parsed,
            )
            targets: list[ClientSocket]
            if candle_key is None and book_key is None and trade_key is None:
                logger.warning("Lighter stream error: %s", message)
                targets = list(self._clients)
            else:
                targets = []
                if candle_key is not None:
                    desired = candle_key in self._channels
                    self._book.fail(candle_key, desired=desired)
                    if desired:
                        targets.extend(self._channels.get(candle_key, ()))
                    logger.warning("Lighter subscription failed for %s: %s", candle_key, message)
                if book_key is not None:
                    desired = book_key in self._order_channels
                    self._order_upstream.fail(book_key, desired=desired)
                    engine = self._engines.get(book_key)
                    if engine is not None and desired:
                        engine.invalidate(message)
                        book_views.append(
                            (list(self._order_channels.get(book_key, ())), engine.view())
                        )
                    if desired:
                        targets.extend(self._order_channels.get(book_key, ()))
                    logger.warning("Lighter subscription failed for %s: %s", book_key, message)
                if trade_key is not None:
                    desired = trade_key in self._trade_channels
                    self._trade_upstream.fail(trade_key, desired=desired)
                    flow = self._flows.get(trade_key)
                    if flow is not None and desired:
                        flow.trades.invalidate(message)
                        flow_views.extend(self._flow_snapshots(trade_key))
                    if desired:
                        targets.extend(self._trade_channels.get(trade_key, ()))
                    logger.warning("Lighter subscription failed for %s: %s", trade_key, message)
        text = json.dumps({"type": "error", "message": message})
        for client in dict.fromkeys(targets):
            self._offer(client, text)
        self._publish_books(book_views)
        self._publish_flows(flow_views)

    async def _sync_upstream(self) -> None:
        async with self._upstream_lock:
            async with self._lock:
                ws = self._ws
                generation = self._generation
                candle_actions = self._book.actions(set(self._channels))
                book_actions = self._order_upstream.actions(set(self._order_channels))
                trade_actions = self._trade_upstream.actions(set(self._trade_channels))
            if ws is None:
                return
            for action, key in candle_actions:
                if not await self._send_upstream(ws, action, key):
                    return
                async with self._lock:
                    if self._ws is not ws or self._generation != generation:
                        return
                    if action == "subscribe":
                        self._book.note_subscribe_sent(key)
                    else:
                        self._book.note_unsubscribe_sent(key)
            syncing: list[tuple[list[ClientSocket], OrderBookView]] = []
            for action, book_key in book_actions:
                if not await self._send_upstream(ws, action, book_key):
                    return
                async with self._lock:
                    if self._ws is not ws or self._generation != generation:
                        return
                    if action == "subscribe":
                        self._order_upstream.note_subscribe_sent(book_key)
                        engine = self._engines.get(book_key)
                        if engine is not None and engine.status == BookStatus.DISCONNECTED:
                            engine.begin_sync()
                            syncing.append(
                                (list(self._order_channels.get(book_key, ())), engine.view())
                            )
                    else:
                        self._order_upstream.note_unsubscribe_sent(book_key)
                        if book_key not in self._order_channels:
                            self._engines.pop(book_key, None)
            trade_syncing: list[tuple[list[ClientSocket], MarketFlow]] = []
            for action, trade_key in trade_actions:
                if not await self._send_upstream(ws, action, trade_key):
                    return
                async with self._lock:
                    if self._ws is not ws or self._generation != generation:
                        return
                    if action == "subscribe":
                        self._trade_upstream.note_subscribe_sent(trade_key)
                        flow = self._flows.get(trade_key)
                        if flow is not None:
                            flow.trades.begin_sync()
                            trade_syncing.extend(self._flow_snapshots(trade_key))
                    else:
                        self._trade_upstream.note_unsubscribe_sent(trade_key)
                        if trade_key not in self._trade_channels:
                            self._flows.pop(trade_key, None)
            self._publish_books(syncing)
            self._publish_flows(trade_syncing)

    async def _send_upstream(
        self,
        ws: Any,
        action: str,
        key: ChannelKey | OrderBookKey | TradeKey,
    ) -> bool:
        channel = _upstream_channel(key)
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
        for book_key, clients in list(self._order_channels.items()):
            clients.discard(client)
            if not clients:
                del self._order_channels[book_key]
        for trade_key, clients in list(self._trade_channels.items()):
            clients.discard(client)
            if not clients:
                del self._trade_channels[trade_key]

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
        sent_book = 0
        sent_flow = 0
        try:
            while True:
                if outbox.book_version != sent_book and outbox.book_text is not None:
                    version = outbox.book_version
                    text = outbox.book_text
                    await client.send_text(text)
                    if outbox.book_version == version:
                        sent_book = version
                    continue
                if outbox.flow_version != sent_flow and outbox.flow_text is not None:
                    version = outbox.flow_version
                    text = outbox.flow_text
                    await client.send_text(text)
                    if outbox.flow_version == version:
                        sent_flow = version
                    continue
                if not outbox.queue.empty():
                    try:
                        text = outbox.queue.get_nowait()
                    except asyncio.QueueEmpty:
                        continue
                    await client.send_text(text)
                    continue
                outbox.wake.clear()
                book_pending = outbox.book_version != sent_book and outbox.book_text is not None
                flow_pending = outbox.flow_version != sent_flow and outbox.flow_text is not None
                if book_pending or flow_pending or not outbox.queue.empty():
                    continue
                await outbox.wake.wait()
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

    def _offer_book(self, targets: list[ClientSocket], view: OrderBookView) -> None:
        text = _book_payload(view)
        for client in targets:
            outbox = self._outboxes.get(client)
            if outbox is not None:
                outbox.offer_book(text)

    def _publish_books(self, items: list[tuple[list[ClientSocket], OrderBookView]]) -> None:
        for targets, view in items:
            self._offer_book(targets, view)

    def _offer_flow(self, targets: list[ClientSocket], flow: MarketFlow) -> None:
        text = _flow_payload(flow)
        for client in targets:
            outbox = self._outboxes.get(client)
            if outbox is not None:
                outbox.offer_flow(text)

    def _publish_flows(self, items: list[tuple[list[ClientSocket], MarketFlow]]) -> None:
        for targets, flow in items:
            self._offer_flow(targets, flow)

    async def _emit_flow(self, key: TradeKey, *, book_timestamp_ms: int | None = None) -> None:
        async with self._lock:
            items = self._flow_snapshots(key, book_timestamp_ms)
        self._publish_flows(items)

    def _flow_snapshots(
        self,
        key: TradeKey,
        book_timestamp_ms: int | None = None,
    ) -> list[tuple[list[ClientSocket], MarketFlow]]:
        """One reading per selected candle period. The caller holds ``self._lock``."""

        flow = self._flows.get(key)
        if flow is None:
            return []
        engine = self._engines.get(OrderBookKey(key.exchange, key.market_id))
        book = engine.view() if engine is not None else None
        if book is not None:
            flow.note_book(book, book_timestamp_ms)
        grouped: dict[int, list[ClientSocket]] = {}
        for client in self._trade_channels.get(key, ()):
            period_ms = self._client_period_ms(client, key)
            if period_ms is None:
                continue
            grouped.setdefault(period_ms, []).append(client)
        now_ms = self._now()
        return [
            (clients, flow.view(book, now_ms, period_ms))
            for period_ms, clients in grouped.items()
        ]

    def _client_period_ms(self, client: ClientSocket, key: TradeKey) -> int | None:
        selection = self._clients.get(client)
        if (
            selection is None
            or selection.exchange != key.exchange
            or selection.market_id != key.market_id
        ):
            return None
        return RESOLUTION_MS.get(selection.resolution)

    async def _refresh_flows(self) -> None:
        interval = self._flow_refresh_seconds
        if interval is None:
            return
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=interval)
                return
            except TimeoutError:
                pass
            async with self._lock:
                items = [
                    item
                    for key in list(self._flows)
                    for item in self._flow_snapshots(key)
                ]
            self._publish_flows(items)

    def _now(self) -> int:
        return self._clock()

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


def _book_payload(view: OrderBookView) -> str:
    return json.dumps({"type": "order_book", "order_book": view.model_dump(mode="json")})


def _flow_payload(flow: MarketFlow) -> str:
    return json.dumps({"type": "market_flow", "flow": flow.model_dump(mode="json")})


def _system_ms() -> int:
    return time.time_ns() // 1_000_000


def _upstream_channel(key: ChannelKey | OrderBookKey | TradeKey) -> str:
    if isinstance(key, OrderBookKey):
        return order_book_channel(key.market_id)
    if isinstance(key, TradeKey):
        return trade_channel(key.market_id)
    return candle_channel(key.market_id, key.resolution)


def _disconnected_books(
    engines: dict[OrderBookKey, OrderBookEngine],
    listeners: dict[OrderBookKey, set[ClientSocket]],
) -> list[tuple[list[ClientSocket], OrderBookView]]:
    published: list[tuple[list[ClientSocket], OrderBookView]] = []
    for key, engine in engines.items():
        engine.disconnect()
        published.append((list(listeners.get(key, ())), engine.view()))
    return published


def _error_keys(
    candles: UpstreamBook[ChannelKey],
    books: UpstreamBook[OrderBookKey],
    trades: UpstreamBook[TradeKey],
    parsed: ParsedStreamMessage,
) -> tuple[ChannelKey | None, OrderBookKey | None, TradeKey | None]:
    """Attribute an exchange error without guessing between channels.

    A channel named on the error selects that subscription. An error with no
    channel selects a subscription only when exactly one subscribe on the
    connection is still unacknowledged.
    """

    if parsed.stream == "order_book" and parsed.market_id is not None:
        return None, OrderBookKey("lighter", parsed.market_id), None
    if parsed.stream == "trade" and parsed.market_id is not None:
        return None, None, TradeKey("lighter", parsed.market_id)
    if parsed.market_id is not None and parsed.resolution is not None:
        return ChannelKey("lighter", parsed.market_id, parsed.resolution), None, None
    if len(candles.sent) + len(books.sent) + len(trades.sent) != 1:
        return None, None, None
    return candles.sole_unacked(), books.sole_unacked(), trades.sole_unacked()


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
