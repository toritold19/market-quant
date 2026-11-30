"""Market discovery normalization."""

from decimal import Decimal

from app.instruments.service import filter_instruments
from app.providers.lighter.normalize import normalize_order_book_details

DETAILS = {
    "code": 200,
    "order_book_details": [
        {
            "symbol": "BETA",
            "market_id": 7,
            "market_type": "perp",
            "status": "active",
            "min_base_amount": "0.00070",
            "min_quote_amount": "10.000000",
            "size_decimals": 5,
            "price_decimals": 1,
            "last_trade_price": Decimal("100.5"),
            "daily_quote_token_volume": Decimal("20"),
            "daily_base_token_volume": Decimal("2"),
            "daily_price_change": Decimal("-1.25"),
            "base_asset_id": 4,
            "quote_asset_id": 5,
            "market_config": {"hidden": False},
        },
        {
            "symbol": "HIDDEN",
            "market_id": 8,
            "market_type": "perp",
            "status": "active",
            "min_base_amount": "1",
            "min_quote_amount": "1",
            "size_decimals": 2,
            "price_decimals": 2,
            "market_config": {"hidden": True},
        },
        {
            "symbol": "SLEEP",
            "market_id": 9,
            "market_type": "perp",
            "status": "inactive",
            "min_base_amount": "1",
            "min_quote_amount": "1",
            "size_decimals": 1,
            "price_decimals": 1,
        },
        {"symbol": "BROKEN", "market_id": 10},
        {"symbol": "", "market_id": 11, "price_decimals": 1, "size_decimals": 1},
    ],
    "spot_order_book_details": [
        {
            "symbol": "ALPHA/QUOTE",
            "market_id": 2049,
            "market_type": "spot",
            "status": "active",
            "min_base_amount": "1.00",
            "min_quote_amount": "0.001000",
            "size_decimals": 2,
            "price_decimals": 4,
            "last_trade_price": Decimal("2.8118"),
            "daily_quote_token_volume": Decimal("5"),
        }
    ],
}


def test_discovery_reads_perp_and_spot_and_skips_incomplete_books() -> None:
    instruments = normalize_order_book_details(DETAILS, exchange="lighter")
    symbols = [instrument.symbol for instrument in instruments]
    assert symbols == ["BETA", "HIDDEN", "SLEEP", "ALPHA/QUOTE"]
    beta = instruments[0]
    assert beta.kind == "perp"
    assert beta.market_id == 7
    assert beta.price_decimals == 1
    assert beta.min_base_amount == Decimal("0.00070")
    assert beta.daily_quote_volume == Decimal("20")
    spot = instruments[-1]
    assert spot.kind == "spot"
    assert spot.market_id == 2049
    assert spot.hidden is False


def test_active_visible_instruments_are_sorted_by_symbol() -> None:
    instruments = normalize_order_book_details(DETAILS, exchange="lighter")
    visible = filter_instruments(instruments, status="active", include_hidden=False)
    assert [instrument.symbol for instrument in visible] == ["ALPHA/QUOTE", "BETA"]


def test_hidden_instruments_can_be_requested() -> None:
    instruments = normalize_order_book_details(DETAILS, exchange="lighter")
    visible = filter_instruments(instruments, status="active", include_hidden=True)
    assert [instrument.symbol for instrument in visible] == ["ALPHA/QUOTE", "BETA", "HIDDEN"]
