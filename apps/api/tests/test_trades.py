"""Trade parsing and history. Payloads follow the Lighter WebSocket trade example.

These tests do not open a socket to Lighter.
"""

from decimal import Decimal

from app.core.decimals import loads_decimal
from app.domain.trades import AggressorSide, TradeEngine, TradeFeedStatus
from app.providers.lighter.normalize import trade_from_wire
from app.providers.lighter.stream import parse_lighter_message

# https://docs.lighter.xyz/api/websocket — Trade example response.
OFFICIAL_UPDATE = """
{
   "channel":"trade:0",
   "liquidation_trades":[],
   "nonce":8630448841,
   "trades":[
      {
         "trade_id":16164557907,
         "trade_id_str":"16164557907",
         "tx_hash":"019f2b9c9cc609196316a569541e135a739728e0837fcfb05c913534e305e503c01d5dcfeabeaf81",
         "type":"trade",
         "market_id":0,
         "market_symbol":"ETH",
         "market_kind":"perps",
         "size":"0.1336",
         "price":"2181.83",
         "usd_amount":"291.492488",
         "ask_id":281476612587355,
         "ask_id_str":"281476612587355",
         "bid_id":562948334068259,
         "bid_id_str":"562948334068259",
         "is_maker_ask":false,
         "block_height":198321831,
         "timestamp":1773854156654
      }
   ],
   "type":"update/trade"
}
"""


def _frame(
    trades: list[dict[str, object]],
    *,
    kind: str = "update/trade",
    market_id: int = 0,
) -> str:
    import json

    return json.dumps(
        {
            "channel": f"trade:{market_id}",
            "liquidation_trades": [],
            "trades": trades,
            "type": kind,
        }
    )


def _print(
    trade_id: str = "1",
    *,
    price: str = "100",
    size: str = "1",
    timestamp: int = 1_700_000_000_000,
    maker_ask: bool | None = True,
    market_id: int = 0,
    usd: str | None = None,
    ask_id: str | None = "ask-1",
    bid_id: str | None = "bid-1",
) -> dict[str, object]:
    payload: dict[str, object] = {
        "trade_id_str": trade_id,
        "market_id": market_id,
        "price": price,
        "size": size,
        "timestamp": timestamp,
        "type": "trade",
    }
    if maker_ask is not None:
        payload["is_maker_ask"] = maker_ask
    if usd is not None:
        payload["usd_amount"] = usd
    if ask_id is not None:
        payload["ask_id_str"] = ask_id
    if bid_id is not None:
        payload["bid_id_str"] = bid_id
    return payload


def test_official_trade_update_is_parsed_without_invented_fields() -> None:
    parsed = parse_lighter_message(loads_decimal(OFFICIAL_UPDATE))
    assert parsed.kind == "trade_update"
    assert parsed.stream == "trade"
    assert parsed.market_id == 0
    assert parsed.detail is None
    assert len(parsed.trades) == 1
    trade = parsed.trades[0]
    assert trade.exchange == "lighter"
    assert trade.instrument == "ETH"
    assert trade.trade_id == "16164557907"
    assert trade.timestamp_ms == 1773854156654
    assert trade.price == Decimal("2181.83")
    assert trade.quantity == Decimal("0.1336")
    assert trade.notional_usd == Decimal("291.492488")
    assert trade.price * trade.quantity == trade.notional_usd
    # is_maker_ask false: aggressive buy, taker id is the bid.
    assert trade.aggressor_side == AggressorSide.BUY
    assert trade.taker_order_id == "562948334068259"
    assert trade.trade_type == "trade"


def test_subscribed_trade_is_the_ack_shape() -> None:
    parsed = parse_lighter_message(
        loads_decimal(_frame([], kind="subscribed/trade"))
    )
    assert parsed.kind == "trade_snapshot"
    assert parsed.trades == ()
    assert parsed.detail is None


def test_missing_identity_timestamp_or_size_is_dropped() -> None:
    missing_id = _print()
    del missing_id["trade_id_str"]
    seconds = _print("2", timestamp=1_700_000_000)
    missing_size = _print("3")
    del missing_size["size"]
    zero_size = _print("4", size="0")
    payload = loads_decimal(_frame([missing_id, seconds, missing_size, zero_size, _print("5")]))
    parsed = parse_lighter_message(payload)
    assert [trade.trade_id for trade in parsed.trades] == ["5"]


def test_unknown_side_is_not_inferred_and_notional_is_not_multiplied() -> None:
    omitted = _print("1", maker_ask=None, usd=None)
    text_flag = _print("2")
    text_flag["is_maker_ask"] = "true"
    bad_usd = _print("3", usd="not-a-number")
    parsed = parse_lighter_message(loads_decimal(_frame([omitted, text_flag, bad_usd])))
    by_id = {trade.trade_id: trade for trade in parsed.trades}
    assert by_id["1"].aggressor_side == AggressorSide.UNKNOWN
    assert by_id["1"].taker_order_id is None
    assert by_id["1"].notional_usd is None
    assert by_id["2"].aggressor_side == AggressorSide.UNKNOWN
    assert by_id["3"].notional_usd is None
    assert by_id["3"].quantity == Decimal("1")


def test_maker_ask_booleans_set_side_and_taker_id() -> None:
    buy = parse_lighter_message(loads_decimal(_frame([_print("9", maker_ask=False)])))
    sell = parse_lighter_message(loads_decimal(_frame([_print("10", maker_ask=True)])))
    assert buy.trades[0].aggressor_side == AggressorSide.BUY
    assert buy.trades[0].taker_order_id == "bid-1"
    assert sell.trades[0].aggressor_side == AggressorSide.SELL
    assert sell.trades[0].taker_order_id == "ask-1"


def test_invalid_maker_ask_types_stay_unknown() -> None:
    number = _print("1")
    number["is_maker_ask"] = 1
    null = _print("2")
    null["is_maker_ask"] = None
    parsed = parse_lighter_message(loads_decimal(_frame([number, null])))
    by_id = {trade.trade_id: trade for trade in parsed.trades}
    assert by_id["1"].aggressor_side == AggressorSide.UNKNOWN
    assert by_id["1"].taker_order_id is None
    assert by_id["2"].aggressor_side == AggressorSide.UNKNOWN
    assert by_id["2"].taker_order_id is None


def test_duplicate_trade_id_in_one_frame_is_kept_once() -> None:
    raw = loads_decimal(_frame([_print("7")]))
    assert isinstance(raw, dict)
    raw["liquidation_trades"] = [raw["trades"][0]]
    parsed = parse_lighter_message(raw)
    assert len(parsed.trades) == 1


def test_other_market_id_on_the_print_is_not_applied() -> None:
    parsed = parse_lighter_message(loads_decimal(_frame([_print("1", market_id=4)])))
    assert parsed.trades == ()


def test_a_non_list_trades_field_is_a_bad_frame() -> None:
    parsed = parse_lighter_message(
        {"type": "update/trade", "channel": "trade:0", "trades": {"trade_id": 1}}
    )
    assert parsed.kind == "trade_update"
    assert parsed.trades == ()
    assert parsed.detail == "trade message is missing trades"


def test_history_dedupes_reorders_and_isolates_markets() -> None:
    first = parse_lighter_message(
        loads_decimal(_frame([_print("2", price="11", timestamp=1_700_000_000_200)]))
    ).trades
    older = parse_lighter_message(
        loads_decimal(_frame([_print("1", price="9", timestamp=1_700_000_000_100)]))
    ).trades
    engine = TradeEngine("lighter", 0, limit=10)
    other = TradeEngine("lighter", 1, limit=10)
    assert engine.accept(first) == 1
    assert engine.accept(first) == 0
    assert engine.accept(older) == 1
    assert other.accept(first) == 0
    assert [trade.trade_id for trade in engine.ordered()] == ["1", "2"]
    assert engine.last_trade_price == Decimal("11")
    assert other.ordered() == []
    assert engine.cvd == Decimal("-2")


def test_reconnect_keeps_history_and_does_not_double_count() -> None:
    parsed = parse_lighter_message(loads_decimal(_frame([_print("4", size="3")])))
    engine = TradeEngine("lighter", 0, limit=10)
    engine.confirm(1_000)
    assert engine.accept(parsed.trades) == 1
    engine.disconnect(1_500)
    assert engine.status == TradeFeedStatus.STALE
    assert engine.ordered()[0].quantity == Decimal("3")
    engine.begin_sync()
    assert engine.status == TradeFeedStatus.STALE
    engine.confirm(2_000)
    assert engine.status == TradeFeedStatus.LIVE
    assert engine.accept(parsed.trades) == 0
    assert engine.cvd == Decimal("-3")
    assert engine.gaps == ((1_500, 2_000),)


def test_trade_object_without_required_fields_does_not_invent_them() -> None:
    assert trade_from_wire({"price": "1", "size": "1"}, exchange="lighter", market_id=0) is None
