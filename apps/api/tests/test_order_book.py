"""Order book snapshots and deltas from verified Lighter payload shapes.

The update fixture is the order book example in the Lighter WebSocket reference.
The snapshot uses the same ``order_book`` object with ``type`` ``subscribed/order_book``,
which the message envelope and the market-data guide define as the acknowledgement
and the full book. These tests do not open a socket to Lighter.
"""

from __future__ import annotations

import json

from app.core.decimals import loads_decimal
from app.domain.order_book import BookStatus, OrderBookEngine
from app.providers.lighter.stream import parse_lighter_message

# https://docs.lighter.xyz/api/websocket — Order Book example response.
OFFICIAL_UPDATE = """
{
   "channel":"order_book:0",
   "last_updated_at":1774884082309144,
   "offset":1558300,
   "order_book":{
      "code":0,
      "asks":[
         {
            "price":"2064.54",
            "size":"0.3285"
         }
      ],
      "bids":[

      ],
      "offset":1558300,
      "nonce":9182390020,
      "last_updated_at":1774884082309144,
      "begin_nonce":9182389998
   },
   "timestamp":1774884082326,
   "type":"update/order_book"
}
"""


def _snapshot(
    *,
    nonce: int,
    bids: list[dict[str, str]],
    asks: list[dict[str, str]],
    code: int | None = 0,
    begin_nonce: int | None = None,
    market_id: int = 0,
) -> str:
    order_book: dict[str, object] = {
        "asks": asks,
        "bids": bids,
        "nonce": nonce,
        "offset": 100,
    }
    if code is not None:
        order_book["code"] = code
    if begin_nonce is not None:
        order_book["begin_nonce"] = begin_nonce
    return json.dumps(
        {
            "type": "subscribed/order_book",
            "channel": f"order_book:{market_id}",
            "offset": 100,
            "order_book": order_book,
        }
    )


def _update(
    *,
    nonce: int,
    begin_nonce: int | None,
    bids: list[dict[str, str]] | None = None,
    asks: list[dict[str, str]] | None = None,
    include_nonce: bool = True,
    market_id: int = 0,
) -> str:
    order_book: dict[str, object] = {
        "code": 0,
        "asks": [] if asks is None else asks,
        "bids": [] if bids is None else bids,
        "offset": 999999,
    }
    if include_nonce:
        order_book["nonce"] = nonce
    if begin_nonce is not None:
        order_book["begin_nonce"] = begin_nonce
    return json.dumps(
        {
            "type": "update/order_book",
            "channel": f"order_book:{market_id}",
            "offset": 999999,
            "order_book": order_book,
        }
    )


def _apply(engine: OrderBookEngine, raw: str) -> str:
    parsed = parse_lighter_message(loads_decimal(raw))
    assert parsed.order_book is not None
    if parsed.kind == "order_book_snapshot":
        return engine.apply_snapshot(parsed.order_book)
    assert parsed.kind == "order_book_update"
    return engine.apply_update(parsed.order_book)


def _engine() -> OrderBookEngine:
    return OrderBookEngine("lighter", 0)


def test_subscribed_order_book_is_the_ack_and_update_is_not() -> None:
    snapshot = parse_lighter_message(loads_decimal(_snapshot(nonce=1, bids=[], asks=[])))
    update = parse_lighter_message(loads_decimal(OFFICIAL_UPDATE))
    assert snapshot.kind == "order_book_snapshot"
    assert snapshot.stream == "order_book"
    assert snapshot.market_id == 0
    assert update.kind == "order_book_update"
    assert update.kind != "subscribed"
    assert update.order_book is not None
    assert update.order_book.nonce == 9182390020
    assert update.order_book.begin_nonce == 9182389998
    assert str(update.order_book.asks[0].price) == "2064.54"
    assert str(update.order_book.asks[0].size) == "0.3285"


def test_valid_snapshot_orders_levels_and_computes_depth() -> None:
    engine = _engine()
    result = _apply(
        engine,
        _snapshot(
            nonce=10,
            begin_nonce=9,
            bids=[
                {"price": "2064.30", "size": "1.0392"},
                {"price": "2064.48", "size": "0.4950"},
            ],
            asks=[
                {"price": "2065.10", "size": "2"},
                {"price": "2064.54", "size": "0.3285"},
            ],
        ),
    )
    assert result == "applied"
    view = engine.view().model_dump(mode="json")
    assert view["status"] == "live"
    assert view["nonce"] == 10
    assert view["best_bid"] == "2064.48"
    assert view["best_ask"] == "2064.54"
    assert view["spread"] == "0.06"
    assert view["mid_price"] == "2064.51"
    assert view["bids"] == [
        {"price": "2064.48", "size": "0.4950", "cumulative": "0.4950"},
        {"price": "2064.30", "size": "1.0392", "cumulative": "1.5342"},
    ]
    assert view["asks"] == [
        {"price": "2064.54", "size": "0.3285", "cumulative": "0.3285"},
        {"price": "2065.10", "size": "2", "cumulative": "2.3285"},
    ]


def test_empty_book_is_live_without_prices() -> None:
    engine = _engine()
    assert _apply(engine, _snapshot(nonce=4, bids=[], asks=[])) == "applied"
    view = engine.view().model_dump(mode="json")
    assert view["status"] == "live"
    assert view["bids"] == []
    assert view["asks"] == []
    assert view["best_bid"] is None
    assert view["best_ask"] is None
    assert view["spread"] is None
    assert view["mid_price"] is None


def test_invalid_snapshots_are_not_live() -> None:
    missing_nonce = _engine()
    raw = json.loads(_snapshot(nonce=1, bids=[], asks=[]))
    del raw["order_book"]["nonce"]
    assert _apply(missing_nonce, json.dumps(raw)) == "invalid"
    assert missing_nonce.view().status == BookStatus.INVALID
    assert missing_nonce.view().bids == []

    rejected = _engine()
    assert _apply(rejected, _snapshot(nonce=1, bids=[], asks=[], code=30000)) == "invalid"
    assert rejected.view().status != BookStatus.LIVE

    bad_level = _engine()
    payload = json.loads(_snapshot(nonce=1, bids=[{"price": "1", "size": "1"}], asks=[]))
    payload["order_book"]["bids"] = [{"price": "nope", "size": "1"}]
    assert _apply(bad_level, json.dumps(payload)) == "invalid"
    assert bad_level.view().model_dump(mode="json")["bids"] == []

    negative = _engine()
    assert (
        _apply(
            negative,
            _snapshot(nonce=1, bids=[{"price": "1", "size": "-1"}], asks=[]),
        )
        == "invalid"
    )
    assert negative.view().status == BookStatus.INVALID


def test_official_update_changes_one_level_and_ignores_offset() -> None:
    engine = _engine()
    _apply(
        engine,
        _snapshot(
            nonce=9182389998,
            bids=[{"price": "2064.30", "size": "1.0392"}],
            asks=[
                {"price": "2064.54", "size": "1"},
                {"price": "2065.00", "size": "2"},
            ],
        ),
    )
    assert _apply(engine, OFFICIAL_UPDATE) == "applied"
    view = engine.view().model_dump(mode="json")
    assert view["status"] == "live"
    assert view["nonce"] == 9182390020
    assert view["best_bid"] == "2064.30"
    assert view["asks"] == [
        {"price": "2064.54", "size": "0.3285", "cumulative": "0.3285"},
        {"price": "2065.00", "size": "2", "cumulative": "2.3285"},
    ]


def test_update_can_add_change_and_remove_levels() -> None:
    engine = _engine()
    _apply(
        engine,
        _snapshot(
            nonce=10,
            bids=[
                {"price": "9", "size": "1"},
                {"price": "8", "size": "1"},
            ],
            asks=[{"price": "11", "size": "1"}],
        ),
    )
    assert (
        _apply(
            engine,
            _update(
                nonce=11,
                begin_nonce=10,
                bids=[
                    {"price": "9", "size": "0"},
                    {"price": "8", "size": "3"},
                    {"price": "7", "size": "4"},
                ],
                asks=[{"price": "12", "size": "5"}, {"price": "11", "size": "0.0000"}],
            ),
        )
        == "applied"
    )
    view = engine.view().model_dump(mode="json")
    assert view["bids"] == [
        {"price": "8", "size": "3", "cumulative": "3"},
        {"price": "7", "size": "4", "cumulative": "7"},
    ]
    assert view["asks"] == [{"price": "12", "size": "5", "cumulative": "5"}]
    assert view["best_bid"] == "8"
    assert view["best_ask"] == "12"
    assert view["spread"] == "4"
    assert view["mid_price"] == "10"


def test_duplicate_out_of_order_gap_and_missing_nonce_invalidate() -> None:
    engine = _engine()
    _apply(
        engine,
        _snapshot(
            nonce=10,
            bids=[{"price": "1", "size": "1"}],
            asks=[{"price": "2", "size": "1"}],
        ),
    )
    duplicate = _update(nonce=11, begin_nonce=10, bids=[{"price": "1", "size": "2"}])
    assert _apply(engine, duplicate) == "applied"
    assert _apply(engine, duplicate) == "invalid"
    assert engine.view().status == BookStatus.INVALID
    assert engine.view().detail == "duplicate nonce"
    assert engine.view().model_dump(mode="json")["bids"] == []
    assert _apply(engine, _update(nonce=12, begin_nonce=11)) == "ignored"
    assert engine.status == BookStatus.INVALID

    engine.begin_resync("duplicate nonce")
    assert engine.view().status == BookStatus.RESYNCING
    restored = _snapshot(
        nonce=30,
        bids=[{"price": "3", "size": "1"}],
        asks=[{"price": "4", "size": "1"}],
    )
    assert _apply(engine, restored) == "applied"
    assert engine.view().status == BookStatus.LIVE
    assert engine.view().nonce == 30

    assert (
        _apply(engine, _update(nonce=28, begin_nonce=27, bids=[{"price": "3", "size": "9"}]))
        == "invalid"
    )
    assert engine.view().detail == "out of order nonce"
    assert engine.view().status != BookStatus.LIVE

    _apply(engine, _snapshot(nonce=40, bids=[{"price": "3", "size": "1"}], asks=[]))
    assert _apply(engine, _update(nonce=44, begin_nonce=42)) == "invalid"
    assert engine.view().detail == "nonce gap"

    _apply(engine, _snapshot(nonce=50, bids=[{"price": "3", "size": "1"}], asks=[]))
    assert _apply(engine, _update(nonce=51, begin_nonce=None)) == "invalid"
    assert engine.view().detail == "missing begin_nonce"
    _apply(engine, _snapshot(nonce=60, bids=[{"price": "3", "size": "1"}], asks=[]))
    assert _apply(engine, _update(nonce=61, begin_nonce=60, include_nonce=False)) == "invalid"
    assert engine.view().detail == "missing nonce"


def test_disconnect_discards_the_book_until_a_new_snapshot() -> None:
    engine = _engine()
    _apply(
        engine,
        _snapshot(nonce=10, bids=[{"price": "1", "size": "1"}], asks=[{"price": "2", "size": "1"}]),
    )
    engine.disconnect()
    view = engine.view()
    assert view.status == BookStatus.DISCONNECTED
    assert view.bids == []
    assert view.best_bid is None
    assert _apply(engine, _update(nonce=11, begin_nonce=10)) == "ignored"
    assert engine.status == BookStatus.DISCONNECTED
    stale = _snapshot(nonce=12, bids=[{"price": "5", "size": "1"}], asks=[])
    assert _apply(engine, stale) == "ignored"
    engine.begin_sync()
    assert engine.view().status == BookStatus.SYNCING
    assert _apply(engine, stale) == "applied"
    assert engine.view().status == BookStatus.LIVE
    assert engine.view().model_dump(mode="json")["best_bid"] == "5"


def test_order_book_error_channel_is_not_a_candle() -> None:
    parsed = parse_lighter_message(
        {"error": {"code": 400, "message": "invalid channel"}, "channel": "order_book/3"}
    )
    assert parsed.kind == "error"
    assert parsed.stream == "order_book"
    assert parsed.market_id == 3
    assert parsed.resolution is None
    colon = parse_lighter_message(
        {"error": {"code": 400, "message": "invalid channel"}, "channel": "order_book:3"}
    )
    assert colon.stream == "order_book"
    assert colon.market_id == 3
