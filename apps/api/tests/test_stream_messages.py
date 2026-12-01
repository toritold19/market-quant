"""Lighter WebSocket frames and browser client messages."""

from datetime import UTC, datetime
from decimal import Decimal

from app.core.decimals import loads_decimal
from app.market_data.hub import connection_error_message, jurisdiction_block, with_readonly
from app.market_data.protocol import InvalidClientMessage, SubscribeCommand, parse_client_message
from app.providers.lighter.stream import parse_lighter_message

OFFICIAL_SUBSCRIBE = """
{
  "type": "subscribed/candle",
  "channel": "candle:0:1m",
  "timestamp": 1778500801812,
  "candles": [
    {
      "t": 1778500800000,
      "o": 2334.89,
      "h": 2335.14,
      "l": 2334.73,
      "c": 2334.73,
      "v": 19.8259,
      "V": 46293.345028,
      "i": 19694821240
    }
  ]
}
"""


def test_official_subscribe_snapshot_normalizes() -> None:
    parsed = parse_lighter_message(loads_decimal(OFFICIAL_SUBSCRIBE))
    assert parsed.kind == "subscribed"
    assert parsed.market_id == 0
    assert parsed.resolution == "1m"
    assert len(parsed.candles) == 1
    candle = parsed.candles[0]
    dumped = candle.model_dump(mode="json")
    assert dumped["open"] == "2334.89"
    assert dumped["close"] == "2334.73"
    assert dumped["base_volume"] == "19.8259"
    assert dumped["quote_volume"] == "46293.345028"
    assert dumped["last_trade_id"] == 19694821240
    assert candle.open_time == datetime.fromtimestamp(1778500800000 / 1000, tz=UTC)
    assert dumped["open_time"].endswith("Z")


def test_subscribe_ack_without_candles_is_still_an_ack() -> None:
    parsed = parse_lighter_message({"type": "subscribed/candle", "channel": "candle:3:1m"})
    assert parsed.kind == "subscribed"
    assert parsed.market_id == 3
    assert parsed.resolution == "1m"
    assert parsed.candles == ()


def test_update_is_not_a_subscription_ack() -> None:
    parsed = parse_lighter_message(
        {
            "type": "update/candle",
            "channel": "candle:4:1m",
            "candles": [
                {"t": 60_000, "o": "1", "h": "1", "l": "1", "c": "1", "v": "1", "V": "1"},
            ],
        }
    )
    assert parsed.kind == "candle"


def test_error_channel_identifies_the_subscription() -> None:
    parsed = parse_lighter_message(
        {"error": {"code": 400, "message": "invalid channel"}, "channel": "candle/4/1m"}
    )
    assert parsed.kind == "error"
    assert parsed.detail == "invalid channel"
    assert parsed.market_id == 4
    assert parsed.resolution == "1m"
    unscoped = parse_lighter_message({"error": {"code": 400, "message": "invalid channel"}})
    assert unscoped.market_id is None
    assert unscoped.resolution is None


def test_rollover_update_is_sorted_oldest_first() -> None:
    payload = {
        "type": "update/candle",
        "channel": "candle:4:5m",
        "timestamp": 100,
        "candles": [
            {"t": 600_000, "o": "2", "h": "3", "l": "1", "c": "2.5", "v": "1", "V": "2"},
            {"t": 300_000, "o": "1", "h": "2", "l": "1", "c": "2", "v": "1", "V": "2"},
        ],
    }
    parsed = parse_lighter_message(payload)
    assert [candle.open_time_ms for candle in parsed.candles] == [300_000, 600_000]
    assert parsed.candles[1].close == Decimal("2.5")


def test_invalid_candle_inside_a_valid_message_is_skipped() -> None:
    payload = {
        "type": "update/candle",
        "channel": "candle:4:1m",
        "candles": [
            {"t": 60_000, "h": "1", "l": "1", "c": "1"},
            {"t": 120_000, "o": "1", "h": "1", "l": "1", "c": "1"},
        ],
    }
    parsed = parse_lighter_message(payload)
    assert parsed.kind == "candle"
    assert len(parsed.candles) == 1
    assert parsed.candles[0].base_volume == Decimal("0")


def test_stream_errors_and_unrelated_channels() -> None:
    error = parse_lighter_message({"error": {"code": 400, "message": "invalid channel"}})
    assert error.kind == "error"
    assert error.detail == "invalid channel"
    assert parse_lighter_message({"type": "connected"}).kind == "connected"
    assert parse_lighter_message({"type": "pong"}).kind == "pong"
    ignored = parse_lighter_message({"type": "update/market_stats", "channel": "market_stats:0"})
    assert ignored.kind == "ignored"
    missing_trades = parse_lighter_message({"type": "update/trade", "channel": "trade:0"})
    assert missing_trades.kind == "trade_update"
    assert missing_trades.detail == "trade message is missing trades"
    assert parse_lighter_message(["nope"]).kind == "ignored"


def test_restricted_region_response_switches_to_readonly_socket() -> None:
    class Response:
        body = b'{"code": 20558, "message": "restricted jurisdiction"}'

    class Rejected(Exception):
        def __init__(self) -> None:
            super().__init__("server rejected WebSocket connection: HTTP 400")
            self.response = Response()

    error = Rejected()
    assert jurisdiction_block(error) is True
    assert "restricted jurisdiction" in connection_error_message(error)
    assert with_readonly("wss://mainnet.zklighter.elliot.ai/stream").endswith("?readonly=true")
    assert (
        with_readonly("wss://mainnet.zklighter.elliot.ai/stream?readonly=true")
        == "wss://mainnet.zklighter.elliot.ai/stream?readonly=true"
    )


def test_client_subscribe_and_reject_unknown_resolution() -> None:
    command = parse_client_message(
        '{"type":"subscribe","exchange":"lighter","market_id":7,"resolution":"1h"}'
    )
    assert isinstance(command, SubscribeCommand)
    assert command.market_id == 7
    unsubscribe = parse_client_message('{"type":"unsubscribe"}')
    assert unsubscribe.type == "unsubscribe"
    for raw in (
        '{"type":"subscribe","exchange":"other","market_id":1,"resolution":"1m"}',
        '{"type":"subscribe","exchange":"lighter","market_id":1,"resolution":"2m"}',
        "not-json",
        '{"type":"trade"}',
    ):
        try:
            parse_client_message(raw)
        except InvalidClientMessage:
            continue
        raise AssertionError(f"expected rejection for {raw}")
