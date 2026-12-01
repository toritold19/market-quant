"""Upstream candle subscription states for one socket generation.

desired channels are the ones browser clients still want. They are not stored
here; the hub passes that set in. The sets below describe the current
connection only and are cleared on disconnect.

sent: a subscribe frame was written, and ``subscribed/candle`` has not arrived.
confirmed: the exchange acknowledged that channel on this connection.
pending_unsubscribe: an unsubscribe frame was written. The docs do not define
an unsubscribe acknowledgement, so the channel is not confirmed after the write.
failed: the exchange rejected the channel. It is not confirmed and is not
retried until the caller clears the failure or the connection is replaced.
"""

from __future__ import annotations

from typing import NamedTuple


class ChannelKey(NamedTuple):
    exchange: str
    market_id: int
    resolution: str


class UpstreamBook:
    def __init__(self) -> None:
        self.sent: set[ChannelKey] = set()
        self.confirmed: set[ChannelKey] = set()
        self.pending_unsubscribe: set[ChannelKey] = set()
        self.failed: set[ChannelKey] = set()

    def reset_connection(self) -> None:
        self.sent.clear()
        self.confirmed.clear()
        self.pending_unsubscribe.clear()
        self.failed.clear()

    def actions(self, desired: set[ChannelKey]) -> list[tuple[str, ChannelKey]]:
        actions: list[tuple[str, ChannelKey]] = []
        active = self.sent | self.confirmed
        for key in sorted(active - desired):
            if key not in self.pending_unsubscribe:
                actions.append(("unsubscribe", key))
        blocked = self.sent | self.confirmed | self.failed | self.pending_unsubscribe
        for key in sorted(desired - blocked):
            actions.append(("subscribe", key))
        resubscribe = self.pending_unsubscribe - self.sent - self.confirmed
        for key in sorted(desired & resubscribe):
            actions.append(("subscribe", key))
        return actions

    def note_subscribe_sent(self, key: ChannelKey) -> None:
        self.pending_unsubscribe.discard(key)
        self.failed.discard(key)
        self.confirmed.discard(key)
        self.sent.add(key)

    def note_unsubscribe_sent(self, key: ChannelKey) -> None:
        self.sent.discard(key)
        self.confirmed.discard(key)
        self.pending_unsubscribe.add(key)

    def confirm(self, key: ChannelKey) -> None:
        self.sent.discard(key)
        self.pending_unsubscribe.discard(key)
        self.failed.discard(key)
        self.confirmed.add(key)

    def fail(self, key: ChannelKey, *, desired: bool) -> None:
        self.sent.discard(key)
        self.confirmed.discard(key)
        self.pending_unsubscribe.discard(key)
        if desired:
            self.failed.add(key)
        else:
            self.failed.discard(key)

    def sole_unacked(self) -> ChannelKey | None:
        if len(self.sent) != 1:
            return None
        return next(iter(self.sent))
