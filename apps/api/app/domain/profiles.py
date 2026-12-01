"""Instrument profiles and the preferred initial market.

A profile is configuration for one kind of instrument: asset class, the session
clock it may use, and display hints. It is not a special code path. Market ids
are never part of a preference. The browser still chooses the active instrument.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from app.domain.models import Instrument


class InstrumentPreference(BaseModel):
    model_config = ConfigDict(frozen=True)

    exchange: str
    symbol: str


class MarketProfile(BaseModel):
    """Static description. Precision fields are hints; the instrument's own decimals win."""

    model_config = ConfigDict(frozen=True)

    profile_id: str
    asset_class: str
    base_asset: str
    quote_asset: str | None = None
    session_profile_id: str | None = None
    reference_calendar_id: str | None = None
    price_decimals: int | None = Field(default=None, ge=0)
    size_decimals: int | None = Field(default=None, ge=0)


@dataclass(frozen=True)
class ProfileBinding:
    exchange: str
    symbol: str
    profile_id: str


FX_SESSION_PROFILE_ID = "fx-cash-analytical"

_PROFILES: dict[str, MarketProfile] = {
    "metal-fx-analytical": MarketProfile(
        profile_id="metal-fx-analytical",
        asset_class="metal",
        base_asset="XAU",
        quote_asset=None,
        session_profile_id=FX_SESSION_PROFILE_ID,
        reference_calendar_id=None,
    ),
}

# Symbol token to a profile. This is data, not a branch inside the session math.
PROFILE_BINDINGS: tuple[ProfileBinding, ...] = (
    ProfileBinding(exchange="lighter", symbol="XAU", profile_id="metal-fx-analytical"),
)


def initial_preference(exchange: str, symbol: str) -> InstrumentPreference:
    return InstrumentPreference(exchange=exchange.strip(), symbol=symbol.strip())


def resolve_market_profile(exchange: str, symbol: str) -> MarketProfile | None:
    for binding in PROFILE_BINDINGS:
        if binding.exchange == exchange and symbol_matches(symbol, binding.symbol):
            profile = _PROFILES.get(binding.profile_id)
            if profile is not None:
                return profile
    return None


def choose_preferred_instrument(
    instruments: list[Instrument] | tuple[Instrument, ...],
    preference: InstrumentPreference,
) -> Instrument | None:
    """Resolve the preference from metadata. Several matches prefer a perp, then identity."""

    if not preference.exchange or not preference.symbol:
        return None
    matches = [
        instrument
        for instrument in instruments
        if instrument.exchange == preference.exchange
        and symbol_matches(instrument.symbol, preference.symbol)
    ]
    if not matches:
        return None
    perps = [instrument for instrument in matches if instrument.kind == "perp"]
    pool = perps or matches
    return sorted(pool, key=lambda instrument: (instrument.symbol, instrument.market_id))[0]


def symbol_matches(symbol: str, token: str) -> bool:
    """True when ``token`` is the base of ``symbol``.

    ``XAU``, ``XAU-USD``, and ``XAUUSD`` match the token ``XAU``. A longer base
    such as ``XAUSTR`` does not, and a market id is not consulted.
    """

    if not symbol or not token:
        return False
    upper = symbol.upper()
    wanted = token.upper()
    if upper == wanted:
        return True
    parts = [part for part in re.split(r"[^A-Za-z0-9]+", upper) if part]
    if parts and parts[0] == wanted:
        return True
    if upper.startswith(wanted):
        rest = upper[len(wanted) :]
        if rest in {"USD", "EUR", "GBP", "JPY", "USDT", "USDC", "BTC"}:
            return True
    return False


def quote_from_symbol(symbol: str, base_asset: str) -> str | None:
    upper = symbol.upper()
    base = base_asset.upper()
    if not base or upper == base:
        return None
    parts = [part for part in re.split(r"[^A-Za-z0-9]+", upper) if part]
    if len(parts) >= 2 and parts[0] == base:
        return parts[1]
    if upper.startswith(base):
        rest = upper[len(base) :]
        if rest in {"USD", "EUR", "GBP", "JPY", "USDT", "USDC", "BTC"}:
            return rest
    return None
