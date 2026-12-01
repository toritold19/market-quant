"""Upstream subscription lifecycle with a mocked WebSocket."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from app.core.config import Settings
from app.market_data.hub import CLIENT_QUEUE_LIMIT, LiveMarketHub
from app.market_data.subscriptions import ChannelKey, OrderBookKey, TradeKey

Predicate = Callable[[list[str]], bool]


class FakeSocket:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self._incoming: asyncio.Queue[str | BaseException | None] = asyncio.Queue()
        self._sent = asyncio.Event()
        self.waiting = False

    async def send(self, data: str) -> None:
        self.sent.append(data)
        self._sent.set()

    def push(self, data: str) -> None:
        self._incoming.put_nowait(data)

    def disconnect(self) -> None:
        self._incoming.put_nowait(ConnectionError("upstream closed"))

    async def close(self) -> None:
        self._incoming.put_nowait(None)

    def __aiter__(self) -> FakeSocket:
        return self

    async def __anext__(self) -> str:
        self.waiting = True
        try:
            item = await self._incoming.get()
        finally:
            self.waiting = False
        if item is None:
            raise StopAsyncIteration
        if isinstance(item, BaseException):
            raise item
        return item

    async def wait_sent(self, predicate: Predicate, timeout: float = 1) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            if predicate(self.sent):
                return
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise AssertionError(f"sent frames did not match: {self.sent}")
            self._sent.clear()
            if predicate(self.sent):
                return
            await asyncio.wait_for(self._sent.wait(), remaining)

    async def wait_idle(self, timeout: float = 1) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            if self.waiting and self._incoming.empty():
                await asyncio.sleep(0)
                if self.waiting and self._incoming.empty():
                    return
            await asyncio.sleep(0)
        raise AssertionError("socket did not go idle")


class ScriptedConnect:
    def __init__(self) -> None:
        self.hold = asyncio.Event()
        self.hold.set()
        self.started = asyncio.Event()
        self.sockets: asyncio.Queue[FakeSocket] = asyncio.Queue()

    def __call__(self, url: str) -> asyncio.AbstractAsyncContextManager[FakeSocket]:
        return self._open()

    @asynccontextmanager
    async def _open(self) -> AsyncIterator[FakeSocket]:
        self.started.set()
        await self.hold.wait()
        socket = FakeSocket()
        await self.sockets.put(socket)
        yield socket


class FakeClient:
    def __init__(self) -> None:
        self.messages: list[str] = []
        self.gate = asyncio.Event()
        self.gate.set()
        self.started = asyncio.Event()
        self._arrived = asyncio.Event()

    async def send_text(self, data: str) -> None:
        self.started.set()
        await self.gate.wait()
        self.messages.append(data)
        self._arrived.set()

    async def wait_messages(self, predicate: Predicate, timeout: float = 1) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            if predicate(self.messages):
                return
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise AssertionError(f"messages did not match: {self.messages}")
            self._arrived.clear()
            if predicate(self.messages):
                return
            await asyncio.wait_for(self._arrived.wait(), remaining)


@asynccontextmanager
async def open_hub(connect: ScriptedConnect) -> AsyncIterator[LiveMarketHub]:
    hub = LiveMarketHub(
        Settings(),
        connector=connect,
        reconnect_backoff=0,
        flow_refresh_seconds=None,
    )
    await hub.start()
    try:
        yield hub
    finally:
        connect.hold.set()
        await hub.stop()


def _frames(sent: list[str], action: str, market_id: int | None = None) -> list[dict[str, object]]:
    frames: list[dict[str, object]] = []
    for raw in sent:
        payload = json.loads(raw)
        if not isinstance(payload, dict) or payload.get("type") != action:
            continue
        if market_id is not None and payload.get("channel") != f"candle/{market_id}/1m":
            if market_id is not None and not str(payload.get("channel", "")).startswith(
                f"candle/{market_id}/"
            ):
                continue
        frames.append(payload)
    return frames


def _ack(market_id: int, resolution: str = "1m", close: str = "10") -> str:
    return json.dumps(
        {
            "type": "subscribed/candle",
            "channel": f"candle:{market_id}:{resolution}",
            "candles": [
                {
                    "t": 60_000,
                    "o": close,
                    "h": close,
                    "l": close,
                    "c": close,
                    "v": "1",
                    "V": "1",
                }
            ],
        }
    )


def _book_frames(
    sent: list[str],
    action: str,
    market_id: int | None = None,
) -> list[dict[str, object]]:
    frames: list[dict[str, object]] = []
    for raw in sent:
        payload = json.loads(raw)
        if not isinstance(payload, dict) or payload.get("type") != action:
            continue
        channel = payload.get("channel")
        if not isinstance(channel, str) or not channel.startswith("order_book/"):
            continue
        if market_id is not None and channel != f"order_book/{market_id}":
            continue
        frames.append(payload)
    return frames


def _book_snapshot(
    market_id: int,
    nonce: int,
    *,
    bids: list[dict[str, str]],
    asks: list[dict[str, str]],
    code: int | None = 0,
) -> str:
    order_book: dict[str, object] = {
        "asks": asks,
        "bids": bids,
        "nonce": nonce,
        "offset": 1558300,
    }
    if code is not None:
        order_book["code"] = code
    return json.dumps(
        {
            "channel": f"order_book:{market_id}",
            "offset": 1558300,
            "order_book": order_book,
            "type": "subscribed/order_book",
        }
    )


def _book_update(
    market_id: int,
    *,
    nonce: int,
    begin_nonce: int,
    bids: list[dict[str, str]] | None = None,
    asks: list[dict[str, str]] | None = None,
) -> str:
    return json.dumps(
        {
            "channel": f"order_book:{market_id}",
            "offset": 41692864,
            "order_book": {
                "code": 0,
                "asks": asks or [],
                "bids": bids or [],
                "offset": 41692864,
                "nonce": nonce,
                "begin_nonce": begin_nonce,
            },
            "type": "update/order_book",
        }
    )


def _trade_frames(
    sent: list[str],
    action: str,
    market_id: int | None = None,
) -> list[dict[str, object]]:
    frames: list[dict[str, object]] = []
    for raw in sent:
        payload = json.loads(raw)
        if not isinstance(payload, dict) or payload.get("type") != action:
            continue
        channel = payload.get("channel")
        if not isinstance(channel, str) or not channel.startswith("trade/"):
            continue
        if market_id is not None and channel != f"trade/{market_id}":
            continue
        frames.append(payload)
    return frames


def _trade_ack(market_id: int) -> str:
    return json.dumps(
        {
            "channel": f"trade:{market_id}",
            "liquidation_trades": [],
            "trades": [],
            "type": "subscribed/trade",
        }
    )


def _order_books(messages: list[str]) -> list[dict[str, object]]:
    books: list[dict[str, object]] = []
    for message in messages:
        payload = json.loads(message)
        if isinstance(payload, dict) and payload.get("type") == "order_book":
            book = payload.get("order_book")
            if isinstance(book, dict):
                books.append(book)
    return books


def _has_book_status(messages: list[str], status: str) -> bool:
    return any(book.get("status") == status for book in _order_books(messages))


def _update(market_id: int, close: str, resolution: str = "1m") -> str:
    return json.dumps(
        {
            "type": "update/candle",
            "channel": f"candle:{market_id}:{resolution}",
            "candles": [
                {
                    "t": 60_000,
                    "o": close,
                    "h": close,
                    "l": close,
                    "c": close,
                    "v": "1",
                    "V": "1",
                }
            ],
        }
    )


async def _connected_socket(connect: ScriptedConnect) -> FakeSocket:
    await asyncio.wait_for(connect.started.wait(), 1)
    return await asyncio.wait_for(connect.sockets.get(), 1)


async def test_subscribe_during_connect_waits_for_the_exchange_ack() -> None:
    connect = ScriptedConnect()
    connect.hold.clear()
    async with open_hub(connect) as hub:
        await asyncio.wait_for(connect.started.wait(), 1)
        client = FakeClient()
        await hub.attach(client)
        await hub.subscribe(client, "lighter", 7, "1m")
        assert hub.confirmed_subscription_count == 0
        assert connect.sockets.empty()
        connect.hold.set()
        socket = await asyncio.wait_for(connect.sockets.get(), 1)
        await socket.wait_sent(lambda sent: len(_frames(sent, "subscribe", 7)) == 1)
        assert hub.confirmed_channels == set()
        assert not any(_message_type(message) == "subscribed" for message in client.messages)
        socket.push(_ack(7))
        await client.wait_messages(
            lambda messages: any(_message_type(message) == "subscribed" for message in messages)
        )
        assert hub.confirmed_channels == {ChannelKey("lighter", 7, "1m")}


async def test_duplicate_subscribe_is_sent_once_and_update_does_not_confirm() -> None:
    connect = ScriptedConnect()
    async with open_hub(connect) as hub:
        socket = await _connected_socket(connect)
        client = FakeClient()
        await hub.attach(client)
        await hub.subscribe(client, "lighter", 7, "1m")
        await hub.subscribe(client, "lighter", 7, "1m")
        assert len(_frames(socket.sent, "subscribe", 7)) == 1
        socket.push(_update(7, "11"))
        await socket.wait_idle()
        assert hub.confirmed_subscription_count == 0
        assert not any(_message_type(message) == "candle" for message in client.messages)
        socket.push(_ack(7, close="10"))
        await client.wait_messages(
            lambda messages: any(_message_type(message) == "candle" for message in messages)
        )
        assert hub.confirmed_channels == {ChannelKey("lighter", 7, "1m")}


async def test_a_later_client_hears_an_already_confirmed_candle_channel() -> None:
    connect = ScriptedConnect()
    async with open_hub(connect) as hub:
        socket = await _connected_socket(connect)
        first = FakeClient()
        await hub.attach(first)
        await hub.subscribe(first, "lighter", 7, "1m")
        socket.push(_ack(7))
        await first.wait_messages(
            lambda messages: any(_message_type(message) == "subscribed" for message in messages)
        )
        second = FakeClient()
        await hub.attach(second)
        await hub.subscribe(second, "lighter", 7, "1m")
        await second.wait_messages(
            lambda messages: any(_message_type(message) == "subscribed" for message in messages)
        )


async def test_instrument_change_unsubscribes_the_previous_channel() -> None:
    connect = ScriptedConnect()
    async with open_hub(connect) as hub:
        socket = await _connected_socket(connect)
        client = FakeClient()
        await hub.attach(client)
        await hub.subscribe(client, "lighter", 1, "1m")
        socket.push(_ack(1))
        await client.wait_messages(
            lambda messages: any(_message_type(message) == "subscribed" for message in messages)
        )
        await hub.subscribe(client, "lighter", 2, "5m")
        assert ChannelKey("lighter", 1, "1m") not in hub.confirmed_channels
        assert ChannelKey("lighter", 2, "5m") not in hub.confirmed_channels
        assert _frames(socket.sent, "unsubscribe", 1)
        subscribed = _frames(socket.sent, "subscribe")
        assert any(frame.get("channel") == "candle/2/5m" for frame in subscribed)


async def test_exchange_error_does_not_leave_the_subscription_active() -> None:
    connect = ScriptedConnect()
    async with open_hub(connect) as hub:
        socket = await _connected_socket(connect)
        client = FakeClient()
        await hub.attach(client)
        await hub.subscribe(client, "lighter", 7, "1m")
        socket.push(
            json.dumps(
                {
                    "error": {"code": 400, "message": "invalid channel"},
                    "channel": "candle:7:1m",
                }
            )
        )
        await client.wait_messages(
            lambda messages: any(_message_type(message) == "error" for message in messages)
        )
        assert hub.confirmed_channels == set()
        assert hub.failed_channels == {ChannelKey("lighter", 7, "1m")}
        assert len(_frames(socket.sent, "subscribe", 7)) == 1
        socket.push(_ack(7))
        await socket.wait_idle()
        assert hub.confirmed_channels == set()


async def test_unscoped_error_is_not_guessed_across_candle_and_order_book() -> None:
    connect = ScriptedConnect()
    async with open_hub(connect) as hub:
        socket = await _connected_socket(connect)
        client = FakeClient()
        await hub.attach(client)
        await hub.subscribe(client, "lighter", 7, "1m")
        await socket.wait_sent(
            lambda sent: len(_frames(sent, "subscribe", 7)) == 1
            and bool(_book_frames(sent, "subscribe"))
        )
        socket.push(json.dumps({"error": {"code": 400, "message": "rejected"}}))
        await socket.wait_idle()
        assert hub.confirmed_channels == set()
        assert hub.failed_channels == set()
        assert hub.failed_order_books == set()
        assert hub.failed_trades == set()


async def test_unscoped_error_fails_the_only_unacked_subscribe() -> None:
    connect = ScriptedConnect()
    async with open_hub(connect) as hub:
        socket = await _connected_socket(connect)
        client = FakeClient()
        await hub.attach(client)
        await hub.subscribe(client, "lighter", 7, "1m")
        socket.push(_book_snapshot(7, 10, bids=[{"price": "1", "size": "1"}], asks=[]))
        await client.wait_messages(lambda messages: _has_book_status(messages, "live"))
        await socket.wait_sent(lambda sent: bool(_trade_frames(sent, "subscribe", 7)))
        socket.push(_trade_ack(7))
        await socket.wait_idle()
        assert hub.confirmed_trades == {TradeKey("lighter", 7)}
        socket.push(json.dumps({"error": {"code": 400, "message": "rejected"}}))
        await socket.wait_idle()
        assert hub.confirmed_channels == set()
        assert ChannelKey("lighter", 7, "1m") in hub.failed_channels
        assert hub.confirmed_order_books == {OrderBookKey("lighter", 7)}
        assert hub.confirmed_trades == {TradeKey("lighter", 7)}


async def test_reconnect_resubscribes_without_keeping_the_old_ack() -> None:
    connect = ScriptedConnect()
    async with open_hub(connect) as hub:
        socket = await _connected_socket(connect)
        client = FakeClient()
        await hub.attach(client)
        await hub.subscribe(client, "lighter", 4, "1m")
        socket.push(_ack(4))
        await client.wait_messages(
            lambda messages: any(_message_type(message) == "subscribed" for message in messages)
        )
        socket.disconnect()
        nxt = await asyncio.wait_for(connect.sockets.get(), 1)
        await nxt.wait_sent(lambda sent: len(_frames(sent, "subscribe", 4)) == 1)
        assert hub.confirmed_channels == set()
        nxt.push(_ack(4, close="12"))

        def acked_twice(messages: list[str]) -> bool:
            return sum(_message_type(message) == "subscribed" for message in messages) == 2

        await client.wait_messages(acked_twice)
        assert hub.confirmed_channels == {ChannelKey("lighter", 4, "1m")}


async def test_detach_unsubscribes_and_drops_later_candles() -> None:
    connect = ScriptedConnect()
    async with open_hub(connect) as hub:
        socket = await _connected_socket(connect)
        client = FakeClient()
        await hub.attach(client)
        await hub.subscribe(client, "lighter", 7, "1m")
        socket.push(_ack(7))
        await client.wait_messages(
            lambda messages: any(_message_type(message) == "candle" for message in messages)
        )
        await hub.detach(client)
        assert _frames(socket.sent, "unsubscribe", 7)
        assert hub.subscription_count == 0
        before = len(client.messages)
        socket.push(_update(7, "99"))
        await socket.wait_idle()
        assert len(client.messages) == before


async def test_a_slow_client_does_not_block_other_subscribers() -> None:
    connect = ScriptedConnect()
    async with open_hub(connect) as hub:
        socket = await _connected_socket(connect)
        slow = FakeClient()
        slow.gate.clear()
        fast = FakeClient()
        await hub.attach(slow)
        await hub.attach(fast)
        await hub.subscribe(slow, "lighter", 7, "1m")
        await hub.subscribe(fast, "lighter", 7, "1m")
        await socket.wait_sent(lambda sent: len(_frames(sent, "subscribe", 7)) == 1)
        socket.push(_ack(7, close="10"))

        def saw_candle(messages: list[str]) -> bool:
            return any(
                "10" in message and _message_type(message) == "candle" for message in messages
            )

        await fast.wait_messages(saw_candle)
        await asyncio.wait_for(slow.started.wait(), 1)
        assert slow.messages == []
        socket.push(_update(7, "77.25"))
        await fast.wait_messages(lambda messages: any("77.25" in message for message in messages))
        assert slow.messages == []


async def test_a_full_client_queue_drops_the_oldest_messages() -> None:
    connect = ScriptedConnect()
    async with open_hub(connect) as hub:
        socket = await _connected_socket(connect)
        client = FakeClient()
        client.gate.clear()
        await hub.attach(client)
        await hub.subscribe(client, "lighter", 7, "1m")
        await socket.wait_sent(lambda sent: len(_frames(sent, "subscribe", 7)) == 1)
        socket.push(_ack(7, close="snapshot"))
        for index in range(100):
            socket.push(_update(7, "111.01" if index == 0 else f"{index + 1}.5"))
        socket.push(_update(7, "222.02"))
        await socket.wait_idle()
        client.gate.set()
        await client.wait_messages(
            lambda messages: any("222.02" in message for message in messages)
        )
        books = [message for message in client.messages if _message_type(message) == "order_book"]
        other = [message for message in client.messages if _message_type(message) != "order_book"]
        assert len(books) <= 1
        assert len(other) <= 1 + CLIENT_QUEUE_LIMIT
        assert not any("111.01" in message for message in other)


async def test_order_book_snapshot_is_delivered_separately_from_candles() -> None:
    connect = ScriptedConnect()
    async with open_hub(connect) as hub:
        socket = await _connected_socket(connect)
        client = FakeClient()
        await hub.attach(client)
        await hub.subscribe(client, "lighter", 0, "1m")
        socket.push(_update_book_before_ack())
        await socket.wait_idle()
        assert hub.confirmed_order_books == set()
        assert not _has_book_status(client.messages, "live")
        socket.push(_ack(0))
        socket.push(
            _book_snapshot(
                0,
                10,
                bids=[{"price": "100", "size": "1"}],
                asks=[{"price": "101", "size": "2"}],
            )
        )
        await client.wait_messages(lambda messages: _has_book_status(messages, "live"))
        await client.wait_messages(
            lambda messages: any(_message_type(message) == "candle" for message in messages)
        )
        live = _order_books(client.messages)[-1]
        assert live["status"] == "live"
        assert live["best_bid"] == "100"
        assert live["best_ask"] == "101"
        kinds = {_message_type(message) for message in client.messages}
        assert "candle" in kinds
        assert "order_book" in kinds
        assert hub.confirmed_channels == {ChannelKey("lighter", 0, "1m")}
        assert hub.confirmed_order_books == {OrderBookKey("lighter", 0)}


async def test_invalid_book_is_not_published_live_and_resyncs_from_a_snapshot() -> None:
    connect = ScriptedConnect()
    async with open_hub(connect) as hub:
        socket = await _connected_socket(connect)
        client = FakeClient()
        await hub.attach(client)
        await hub.subscribe(client, "lighter", 0, "1m")
        socket.push(
            _book_snapshot(
                0,
                10,
                bids=[{"price": "100", "size": "1"}],
                asks=[{"price": "101", "size": "2"}],
            )
        )
        await client.wait_messages(lambda messages: _has_book_status(messages, "live"))
        before = len(client.messages)
        socket.push(_book_update(0, nonce=14, begin_nonce=12))
        await socket.wait_sent(lambda sent: len(_book_frames(sent, "subscribe", 0)) >= 2)

        def invalidated(messages: list[str]) -> bool:
            later = _order_books(messages[before:])
            return bool(later) and all(book.get("status") != "live" for book in later)

        await client.wait_messages(invalidated)
        assert _book_frames(socket.sent, "unsubscribe", 0)
        gap = _order_books(client.messages[before:])[-1]
        assert gap["status"] in {"invalid", "resyncing"}
        assert gap["bids"] == []
        assert gap["asks"] == []
        socket.push(
            _book_snapshot(
                0,
                20,
                bids=[{"price": "90", "size": "3"}],
                asks=[{"price": "91", "size": "4"}],
            )
        )
        await client.wait_messages(lambda messages: _order_books(messages)[-1].get("nonce") == 20)
        restored = _order_books(client.messages)[-1]
        assert restored["status"] == "live"
        assert restored["best_bid"] == "90"


async def test_disconnect_and_instrument_change_do_not_keep_a_live_book() -> None:
    connect = ScriptedConnect()
    async with open_hub(connect) as hub:
        socket = await _connected_socket(connect)
        first = FakeClient()
        second = FakeClient()
        await hub.attach(first)
        await hub.attach(second)
        await hub.subscribe(first, "lighter", 1, "1m")
        await hub.subscribe(second, "lighter", 1, "1m")
        await socket.wait_sent(lambda sent: len(_book_frames(sent, "subscribe", 1)) == 1)
        socket.push(
            _book_snapshot(
                1,
                5,
                bids=[{"price": "10", "size": "1"}],
                asks=[{"price": "11", "size": "1"}],
            )
        )
        await first.wait_messages(lambda messages: _has_book_status(messages, "live"))
        await second.wait_messages(lambda messages: _has_book_status(messages, "live"))
        await hub.subscribe(first, "lighter", 2, "5m")
        await first.wait_messages(
            lambda messages: _order_books(messages)[-1].get("market_id") == 2
            and _order_books(messages)[-1].get("status") != "live"
        )
        switched = _order_books(first.messages)[-1]
        assert switched["bids"] == []
        socket.push(_book_update(1, nonce=6, begin_nonce=5, bids=[{"price": "10", "size": "4"}]))
        await second.wait_messages(
            lambda messages: _order_books(messages)[-1].get("best_bid") == "10"
            and _order_books(messages)[-1].get("bids") == [
                {"price": "10", "size": "4", "cumulative": "4"}
            ]
        )
        assert _order_books(first.messages)[-1]["market_id"] == 2
        socket.disconnect()
        nxt = await asyncio.wait_for(connect.sockets.get(), 1)
        await nxt.wait_sent(lambda sent: bool(_book_frames(sent, "subscribe", 1)))
        await second.wait_messages(
            lambda messages: _order_books(messages)[-1].get("status") != "live"
        )
        nxt.push(_book_update(1, nonce=7, begin_nonce=6, bids=[{"price": "10", "size": "9"}]))
        await nxt.wait_idle()
        assert _order_books(second.messages)[-1]["status"] != "live"
        nxt.push(
            _book_snapshot(
                1,
                30,
                bids=[{"price": "12", "size": "1"}],
                asks=[{"price": "13", "size": "1"}],
            )
        )
        await second.wait_messages(lambda messages: _order_books(messages)[-1].get("nonce") == 30)
        assert _order_books(second.messages)[-1]["status"] == "live"
        assert _order_books(first.messages)[-1]["market_id"] == 2


async def test_a_slow_client_keeps_only_the_latest_order_book() -> None:
    connect = ScriptedConnect()
    async with open_hub(connect) as hub:
        socket = await _connected_socket(connect)
        client = FakeClient()
        client.gate.clear()
        await hub.attach(client)
        await hub.subscribe(client, "lighter", 0, "1m")
        socket.push(
            _book_snapshot(
                0,
                10,
                bids=[{"price": "100", "size": "1"}],
                asks=[{"price": "101", "size": "1"}],
            )
        )
        socket.push(_book_update(0, nonce=11, begin_nonce=10, bids=[{"price": "100", "size": "2"}]))
        socket.push(_book_update(0, nonce=15, begin_nonce=13))
        await socket.wait_sent(lambda sent: len(_book_frames(sent, "subscribe", 0)) >= 2)
        client.gate.set()
        await client.wait_messages(
            lambda messages: bool(_order_books(messages))
            and _order_books(messages)[-1].get("status") == "resyncing"
        )
        books = _order_books(client.messages)
        assert books
        assert all(book["status"] != "live" for book in books)
        assert books[-1]["status"] == "resyncing"
        assert books[-1]["bids"] == []
        assert books[-1]["asks"] == []
        assert len(books) < 4


def _update_book_before_ack() -> str:
    return _book_update(0, nonce=11, begin_nonce=10)


def _flows(messages: list[str]) -> list[dict[str, object]]:
    flows: list[dict[str, object]] = []
    for message in messages:
        payload = json.loads(message)
        if isinstance(payload, dict) and payload.get("type") == "market_flow":
            flow = payload.get("flow")
            if isinstance(flow, dict):
                flows.append(flow)
    return flows


def _trade_print(
    market_id: int,
    trade_id: str,
    price: str,
    size: str = "0.1336",
    timestamp: int = 1773854156654,
) -> str:
    return json.dumps(
        {
            "channel": f"trade:{market_id}",
            "liquidation_trades": [],
            "trades": [
                {
                    "trade_id_str": trade_id,
                    "type": "trade",
                    "market_id": market_id,
                    "market_symbol": "ETH",
                    "size": size,
                    "price": price,
                    "usd_amount": "291.492488",
                    "ask_id_str": "ask-1",
                    "bid_id_str": "bid-1",
                    "is_maker_ask": False,
                    "timestamp": timestamp,
                }
            ],
            "type": "update/trade",
        }
    )


@asynccontextmanager
async def open_flow_hub(connect: ScriptedConnect) -> AsyncIterator[LiveMarketHub]:
    hub = LiveMarketHub(
        Settings(),
        connector=connect,
        reconnect_backoff=0,
        flow_refresh_seconds=None,
        clock=lambda: 1_773_854_157_000,
    )
    await hub.start()
    try:
        yield hub
    finally:
        connect.hold.set()
        await hub.stop()


async def test_trade_prints_set_last_trade_price_and_do_not_replace_candle_close() -> None:
    connect = ScriptedConnect()
    async with open_flow_hub(connect) as hub:
        socket = await _connected_socket(connect)
        client = FakeClient()
        await hub.attach(client)
        await hub.subscribe(client, "lighter", 0, "1m")
        await socket.wait_sent(lambda sent: bool(_trade_frames(sent, "subscribe", 0)))
        socket.push(_ack(0, close="10"))
        socket.push(_trade_print(0, "16164557907", "2181.83"))
        await client.wait_messages(
            lambda messages: bool(_flows(messages))
            and _flows(messages)[-1].get("last_trade_price") == "2181.83"
        )
        flow = _flows(client.messages)[-1]
        assert flow["feed_status"] == "live"
        volume = flow["volume"]
        assert isinstance(volume, dict)
        windows = volume["windows"]
        assert isinstance(windows, list)
        assert windows[0]["base_quantity"] == "0.1336"
        assert windows[0]["usd_amount"] == "291.492488"
        candles = [
            json.loads(message)["candle"]["close"]
            for message in client.messages
            if _message_type(message) == "candle"
        ]
        assert "10" in candles
        assert flow["last_trade_price"] != "10"
        socket.push(_trade_print(0, "16164557907", "2181.83"))
        await socket.wait_idle()
        again = _flows(client.messages)[-1]
        again_volume = again["volume"]
        assert isinstance(again_volume, dict)
        again_windows = again_volume["windows"]
        assert isinstance(again_windows, list)
        assert again_windows[0]["base_quantity"] == "0.1336"
        assert again_windows[0]["trade_count"] == 1


async def test_trade_disconnect_is_stale_and_a_new_instrument_starts_clean() -> None:
    connect = ScriptedConnect()
    async with open_flow_hub(connect) as hub:
        socket = await _connected_socket(connect)
        client = FakeClient()
        await hub.attach(client)
        await hub.subscribe(client, "lighter", 0, "1m")
        await socket.wait_sent(lambda sent: bool(_trade_frames(sent, "subscribe", 0)))
        socket.push(_trade_print(0, "1", "20", "1"))
        await client.wait_messages(
            lambda messages: bool(_flows(messages))
            and _flows(messages)[-1].get("last_trade_price") == "20"
        )
        socket.disconnect()
        await client.wait_messages(
            lambda messages: bool(_flows(messages))
            and _flows(messages)[-1].get("feed_status") == "stale"
        )
        stale = _flows(client.messages)[-1]
        assert stale["last_trade_price"] == "20"
        assert stale["market_id"] == 0
        nxt = await asyncio.wait_for(connect.sockets.get(), 1)
        await hub.subscribe(client, "lighter", 2, "1m")
        await client.wait_messages(
            lambda messages: bool(_flows(messages)) and _flows(messages)[-1].get("market_id") == 2
        )
        switched = _flows(client.messages)[-1]
        assert switched["last_trade_price"] is None
        assert switched["feed_status"] != "live"
        await nxt.wait_sent(lambda sent: bool(_trade_frames(sent, "subscribe", 2)))
        nxt.push(_trade_print(2, "9", "8", "1"))
        await client.wait_messages(
            lambda messages: _flows(messages)[-1].get("last_trade_price") == "8"
        )
        assert _flows(client.messages)[-1]["market_id"] == 2


async def test_flow_windows_follow_the_selected_candle_period() -> None:
    clock = 1_773_854_157_000
    connect = ScriptedConnect()
    async with open_flow_hub(connect) as hub:
        socket = await _connected_socket(connect)
        minute = FakeClient()
        await hub.attach(minute)
        await hub.subscribe(minute, "lighter", 0, "1m")
        await socket.wait_sent(lambda sent: bool(_trade_frames(sent, "subscribe", 0)))
        socket.push(_trade_print(0, "old", "10", "1", clock - 90_000))
        socket.push(_trade_print(0, "new", "11", "2", clock - 1_000))
        await minute.wait_messages(
            lambda messages: _window_ms(messages) == 60_000 and _window_quantity(messages) == "2"
        )
        quarter = FakeClient()
        await hub.attach(quarter)
        await hub.subscribe(quarter, "lighter", 0, "15m")
        await quarter.wait_messages(
            lambda messages: _window_ms(messages) == 900_000 and _window_quantity(messages) == "3"
        )
        assert _window_ms(minute.messages) == 60_000
        await hub.subscribe(minute, "lighter", 0, "5m")
        await minute.wait_messages(lambda messages: _window_ms(messages) == 300_000)
        widened = _flows(minute.messages)[-1]
        assert _window_quantity(minute.messages) == "3"
        assert widened["delta"]["window_ms"] == 300_000
        assert widened["delta"]["cvd"] == "3"
        assert widened["large_trades"]["window_ms"] == 300_000
        assert widened["liquidity"]["window_ms"] == 300_000
        assert widened["sweeps"]["window_ms"] == 300_000
        assert widened["absorption"]["window_ms"] == 300_000
        await hub.subscribe(minute, "lighter", 2, "5m")
        await minute.wait_messages(
            lambda messages: _flows(messages)[-1].get("market_id") == 2
        )
        switched = _flows(minute.messages)[-1]
        assert switched["last_trade_price"] is None
        assert _window_quantity(minute.messages) != "3"


def _window_ms(messages: list[str]) -> object:
    flows = _flows(messages)
    if not flows:
        return None
    volume = flows[-1].get("volume")
    if not isinstance(volume, dict):
        return None
    windows = volume.get("windows")
    if not isinstance(windows, list) or not windows or not isinstance(windows[0], dict):
        return None
    return windows[0].get("window_ms")


def _window_quantity(messages: list[str]) -> object:
    flows = _flows(messages)
    if not flows:
        return None
    volume = flows[-1].get("volume")
    if not isinstance(volume, dict):
        return None
    windows = volume.get("windows")
    if not isinstance(windows, list) or not windows or not isinstance(windows[0], dict):
        return None
    return windows[0].get("base_quantity")


async def test_a_trade_channel_error_marks_flow_invalid() -> None:
    connect = ScriptedConnect()
    async with open_flow_hub(connect) as hub:
        socket = await _connected_socket(connect)
        client = FakeClient()
        await hub.attach(client)
        await hub.subscribe(client, "lighter", 3, "1m")
        await socket.wait_sent(lambda sent: bool(_trade_frames(sent, "subscribe", 3)))
        socket.push(_trade_print(3, "1", "5", "2"))
        await client.wait_messages(
            lambda messages: bool(_flows(messages))
            and _flows(messages)[-1].get("feed_status") == "live"
        )
        socket.push(
            json.dumps(
                {"error": {"code": 400, "message": "trade rejected"}, "channel": "trade/3"}
            )
        )
        await client.wait_messages(
            lambda messages: bool(_flows(messages))
            and _flows(messages)[-1].get("feed_status") == "invalid"
        )
        flow = _flows(client.messages)[-1]
        volume = flow["volume"]
        assert isinstance(volume, dict)
        assert volume["status"] == "invalid"
        windows = volume["windows"]
        assert isinstance(windows, list)
        assert windows[0]["base_quantity"] is None
        assert flow["last_trade_price"] is None


def _message_type(message: str) -> object:
    payload = json.loads(message)
    if isinstance(payload, dict):
        return payload.get("type")
    return None
