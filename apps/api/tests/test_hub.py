"""Upstream subscription lifecycle with a mocked WebSocket."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from app.core.config import Settings
from app.market_data.hub import CLIENT_QUEUE_LIMIT, LiveMarketHub
from app.market_data.subscriptions import ChannelKey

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
    hub = LiveMarketHub(Settings(), connector=connect, reconnect_backoff=0)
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


async def test_unscoped_error_fails_the_only_unacked_subscribe() -> None:
    connect = ScriptedConnect()
    async with open_hub(connect) as hub:
        socket = await _connected_socket(connect)
        client = FakeClient()
        await hub.attach(client)
        await hub.subscribe(client, "lighter", 7, "1m")
        socket.push(json.dumps({"error": {"code": 400, "message": "rejected"}}))
        await socket.wait_idle()
        assert hub.confirmed_channels == set()
        assert ChannelKey("lighter", 7, "1m") in hub.failed_channels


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
        assert len(client.messages) <= 1 + CLIENT_QUEUE_LIMIT
        assert not any("111.01" in message for message in client.messages)


def _message_type(message: str) -> object:
    payload = json.loads(message)
    if isinstance(payload, dict):
        return payload.get("type")
    return None
