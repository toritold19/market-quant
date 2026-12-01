"""Preferred instrument and market profile resolution."""

from decimal import Decimal

from app.domain.models import Instrument
from app.domain.profiles import (
    choose_preferred_instrument,
    initial_preference,
    resolve_market_profile,
    symbol_matches,
)


def _instrument(**overrides: object) -> Instrument:
    values: dict[str, object] = {
        "exchange": "lighter",
        "symbol": "ETH",
        "market_id": 1,
        "kind": "perp",
        "status": "active",
        "price_decimals": 2,
        "size_decimals": 4,
        "min_base_amount": Decimal("0.001"),
        "min_quote_amount": Decimal("10"),
    }
    values.update(overrides)
    return Instrument.model_validate(values)


def test_symbol_match_accepts_the_base_and_rejects_a_longer_ticker() -> None:
    assert symbol_matches("XAU", "XAU")
    assert symbol_matches("XAU-USD", "XAU")
    assert symbol_matches("xauusd", "XAU")
    assert not symbol_matches("XAUSTR", "XAU")
    assert not symbol_matches("MAXAU", "XAU")
    assert not symbol_matches("ETH", "XAU")


def test_preference_resolves_xau_from_metadata_and_ignores_market_id() -> None:
    # Lighter's XAU perpetual was market id 92 when this was written.
    # That number is a validation reference only. Selection never compares it.
    reference_market_id = 92
    preference = initial_preference("lighter", "XAU")
    selected = choose_preferred_instrument(
        [
            _instrument(symbol="ETH", market_id=reference_market_id),
            _instrument(symbol="XAU-USD", market_id=7, kind="perp"),
            _instrument(symbol="XAU", market_id=3, kind="spot"),
        ],
        preference,
    )
    assert selected is not None
    assert selected.market_id == 7
    assert selected.market_id != reference_market_id


def test_a_missing_symbol_does_not_invent_an_instrument() -> None:
    preference = initial_preference("lighter", "XAU")
    catalog = [_instrument(symbol="ETH", market_id=92)]
    assert choose_preferred_instrument(catalog, preference) is None


def test_profile_follows_the_symbol_and_is_absent_for_other_markets() -> None:
    xau = resolve_market_profile("lighter", "XAUUSD")
    assert xau is not None
    assert xau.session_profile_id == "fx-cash-analytical"
    assert xau.asset_class == "metal"
    assert xau.reference_calendar_id is None
    assert resolve_market_profile("lighter", "ETH") is None
    assert resolve_market_profile("other", "XAU") is None
