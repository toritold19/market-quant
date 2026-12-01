"""Analytical session clocks and the levels read from candles and trades.

Sessions are configuration: a name, an IANA timezone, and a local start and end.
Instants are UTC milliseconds. Nothing here stores a selected instrument, and
nothing here treats an analytical window as an exchange close.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field

from app.core.decimals import DecimalJson
from app.domain.models import Candle, Instrument
from app.domain.profiles import (
    FX_SESSION_PROFILE_ID,
    MarketProfile,
    quote_from_symbol,
    resolve_market_profile,
)
from app.domain.resolutions import RESOLUTION_MS
from app.domain.trades import Trade

Quality = Literal["complete", "provisional", "partial", "unavailable"]
SessionState = Literal["upcoming", "active", "completed"]
VwapBasis = Literal["trade", "candle_approximation"]

# 500 fifteen-minute bars cover the previous UTC day and the analytical windows.
# Five-minute history capped at 500 bars does not.
SESSION_RESOLUTION = "15m"
SESSION_CANDLE_LIMIT = 500

_UNVERIFIED_DETAIL = (
    "No hay un calendario de referencia verificado para este instrumento. "
    "Las ventanas analíticas no marcan el mercado como cerrado."
)
_NO_PROFILE_NOTE = "Este instrumento no tiene un perfil de sesiones analíticas."
_SOURCE_NOTE = (
    "Los niveles salen de velas de 15 minutos. Quinientas velas cubren el día UTC "
    "anterior y las ventanas analíticas. Una vela que cruza un límite no entra, "
    "y los huecos no se rellenan."
)


class SessionWindow(BaseModel):
    model_config = ConfigDict(frozen=True)

    window_id: str
    name: str
    timezone: str
    start_hour: int = Field(ge=0, le=23)
    start_minute: int = Field(ge=0, le=59)
    end_hour: int = Field(ge=0, le=23)
    end_minute: int = Field(ge=0, le=59)


class SessionProfile(BaseModel):
    model_config = ConfigDict(frozen=True)

    profile_id: str
    label: str
    kind: Literal["analytical"]
    source: str
    windows: tuple[SessionWindow, ...]


class SessionLevels(BaseModel):
    quality: Quality
    open: DecimalJson | None = None
    high: DecimalJson | None = None
    low: DecimalJson | None = None
    close: DecimalJson | None = None
    range: DecimalJson | None = None
    range_percent: DecimalJson | None = None
    volume: DecimalJson | None = None
    vwap: DecimalJson | None = None
    vwap_basis: VwapBasis | None = None
    buckets_expected: int = 0
    buckets_present: int = 0
    note: str | None = None


class SessionOccurrence(BaseModel):
    window_id: str
    name: str
    timezone: str
    state: SessionState
    start_ms: int
    end_ms: int
    levels: SessionLevels


class DayWindow(BaseModel):
    timezone: Literal["UTC"]
    start_ms: int
    end_ms: int
    levels: SessionLevels


class SessionTransition(BaseModel):
    window_id: str
    name: str
    timezone: str
    kind: Literal["open", "close"]
    at_ms: int


class ReferenceCalendar(BaseModel):
    status: Literal["unverified"]
    calendar_id: str | None = None
    detail: str


class ExchangeAvailability(BaseModel):
    status: str
    source: str
    detail: str


class SessionSnapshot(BaseModel):
    exchange: str
    market_id: int
    symbol: str
    profile: MarketProfile | None
    quote_asset: str | None
    session_profile: SessionProfile | None
    source_resolution: str | None
    source_note: str
    reference_calendar: ReferenceCalendar
    exchange_availability: ExchangeAvailability
    occurrences: list[SessionOccurrence]
    daily: DayWindow | None
    previous_day: DayWindow | None
    next_transition: SessionTransition | None


_FX_SOURCE = (
    "Ventanas analíticas alineadas al reloj local de las sesiones de efectivo de divisas: "
    "Tokio 09:00–18:00 Asia/Tokyo (00:00–09:00 UTC, sin horario de verano), "
    "Londres 08:00–17:00 Europe/London y Nueva York 08:00–17:00 America/New_York. "
    "Es el convenio horario que usan los manuales de sesión de divisas, no un aviso de "
    "Lighter, ni el horario de COMEX o de la LBMA. No se verificó un calendario oficial "
    "para estos límites, así que no son una apertura oficial y no cierran el perpetuo."
)

FX_CASH_PROFILE = SessionProfile(
    profile_id=FX_SESSION_PROFILE_ID,
    label="Sesiones analíticas de efectivo",
    kind="analytical",
    source=_FX_SOURCE,
    windows=(
        SessionWindow(
            window_id="asia",
            name="Asia",
            timezone="Asia/Tokyo",
            start_hour=9,
            start_minute=0,
            end_hour=18,
            end_minute=0,
        ),
        SessionWindow(
            window_id="london",
            name="Londres",
            timezone="Europe/London",
            start_hour=8,
            start_minute=0,
            end_hour=17,
            end_minute=0,
        ),
        SessionWindow(
            window_id="new_york",
            name="Nueva York",
            timezone="America/New_York",
            start_hour=8,
            start_minute=0,
            end_hour=17,
            end_minute=0,
        ),
    ),
)

_SESSION_PROFILES: dict[str, SessionProfile] = {FX_CASH_PROFILE.profile_id: FX_CASH_PROFILE}


def session_profile_by_id(profile_id: str | None) -> SessionProfile | None:
    if profile_id is None:
        return None
    return _SESSION_PROFILES.get(profile_id)


def build_session_snapshot(
    instrument: Instrument,
    candles: list[Candle] | tuple[Candle, ...],
    *,
    now_ms: int,
    resolution: str,
    trades: list[Trade] | tuple[Trade, ...] = (),
    trade_tape_complete: bool = False,
) -> SessionSnapshot:
    profile = resolve_market_profile(instrument.exchange, instrument.symbol)
    session_profile = (
        session_profile_by_id(profile.session_profile_id) if profile is not None else None
    )
    quote = profile.quote_asset if profile and profile.quote_asset else None
    if quote is None and profile is not None:
        quote = quote_from_symbol(instrument.symbol, profile.base_asset)
    availability = ExchangeAvailability(
        status=instrument.status or "unknown",
        source="instrument discovery",
        detail=(
            "Estado con el que el exchange lista este mercado. "
            "No es el horario de un mercado de contado."
        ),
    )
    reference = ReferenceCalendar(
        status="unverified",
        calendar_id=profile.reference_calendar_id if profile else None,
        detail=_UNVERIFIED_DETAIL,
    )
    if resolution not in RESOLUTION_MS:
        return _empty_snapshot(
            instrument,
            profile,
            quote,
            session_profile,
            availability,
            reference,
            source_note=f"Resolución no soportada: {resolution}.",
        )
    step = RESOLUTION_MS[resolution]
    owned = [
        candle
        for candle in candles
        if candle.exchange == instrument.exchange
        and candle.market_id == instrument.market_id
        and candle.resolution == resolution
    ]
    occurrences: list[SessionOccurrence] = []
    if session_profile is not None:
        for window, start_ms, end_ms, state in _selected_occurrences(session_profile, now_ms):
            levels = (
                _unavailable("La sesión todavía no empieza.")
                if state == "upcoming"
                else _measure(
                    owned,
                    step=step,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    now_ms=now_ms,
                    trades=trades,
                    trade_tape_complete=trade_tape_complete,
                    exchange=instrument.exchange,
                    market_id=instrument.market_id,
                )
            )
            occurrences.append(
                SessionOccurrence(
                    window_id=window.window_id,
                    name=window.name,
                    timezone=window.timezone,
                    state=state,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    levels=levels,
                )
            )
    day_ms = 86_400_000
    day_start = (now_ms // day_ms) * day_ms
    daily = DayWindow(
        timezone="UTC",
        start_ms=day_start,
        end_ms=day_start + day_ms,
        levels=_measure(
            owned,
            step=step,
            start_ms=day_start,
            end_ms=day_start + day_ms,
            now_ms=now_ms,
            trades=(),
            trade_tape_complete=False,
            exchange=instrument.exchange,
            market_id=instrument.market_id,
        ),
    )
    previous_start = day_start - day_ms
    previous = DayWindow(
        timezone="UTC",
        start_ms=previous_start,
        end_ms=day_start,
        levels=_measure(
            owned,
            step=step,
            start_ms=previous_start,
            end_ms=day_start,
            now_ms=now_ms,
            trades=(),
            trade_tape_complete=False,
            exchange=instrument.exchange,
            market_id=instrument.market_id,
        ),
    )
    note = _SOURCE_NOTE if session_profile is not None or owned else _NO_PROFILE_NOTE
    if session_profile is None:
        note = _NO_PROFILE_NOTE
    return SessionSnapshot(
        exchange=instrument.exchange,
        market_id=instrument.market_id,
        symbol=instrument.symbol,
        profile=profile,
        quote_asset=quote,
        session_profile=session_profile,
        source_resolution=resolution,
        source_note=note,
        reference_calendar=reference,
        exchange_availability=availability,
        occurrences=occurrences,
        daily=daily,
        previous_day=previous,
        next_transition=_next_transition(occurrences),
    )


def window_bounds(window: SessionWindow, day: date) -> tuple[int, int]:
    """Local start and end of one occurrence, as UTC milliseconds."""

    zone = _zone(window.timezone)
    start_clock = time(window.start_hour, window.start_minute)
    end_clock = time(window.end_hour, window.end_minute)
    start = datetime.combine(day, start_clock, tzinfo=zone)
    crosses = (window.end_hour, window.end_minute) <= (window.start_hour, window.start_minute)
    end = datetime.combine(day + timedelta(days=1) if crosses else day, end_clock, tzinfo=zone)
    return _millis(start), _millis(end)


def _selected_occurrences(
    profile: SessionProfile,
    now_ms: int,
) -> list[tuple[SessionWindow, int, int, SessionState]]:
    selected: list[tuple[SessionWindow, int, int, SessionState]] = []
    for window in profile.windows:
        _zone(window.timezone)
        local_day = datetime.fromtimestamp(now_ms / 1000, ZoneInfo(window.timezone)).date()
        candidates: list[tuple[int, int]] = []
        seen: set[tuple[int, int]] = set()
        for offset in range(-2, 3):
            bounds = window_bounds(window, local_day + timedelta(days=offset))
            if bounds not in seen:
                seen.add(bounds)
                candidates.append(bounds)
        completed = [bounds for bounds in candidates if bounds[1] <= now_ms]
        active = [bounds for bounds in candidates if bounds[0] <= now_ms < bounds[1]]
        upcoming = [bounds for bounds in candidates if bounds[0] > now_ms]
        if completed:
            start_ms, end_ms = max(completed)
            selected.append((window, start_ms, end_ms, "completed"))
        if active:
            start_ms, end_ms = min(active)
            selected.append((window, start_ms, end_ms, "active"))
        if upcoming:
            start_ms, end_ms = min(upcoming)
            selected.append((window, start_ms, end_ms, "upcoming"))
    return selected


def _measure(
    candles: list[Candle],
    *,
    step: int,
    start_ms: int,
    end_ms: int,
    now_ms: int,
    trades: list[Trade] | tuple[Trade, ...],
    trade_tape_complete: bool,
    exchange: str,
    market_id: int,
) -> SessionLevels:
    if now_ms < start_ms:
        return _unavailable("La sesión todavía no empieza.")
    if end_ms <= start_ms or step <= 0:
        return _unavailable("La ventana no tiene duración.")
    reasons: list[str] = []
    if start_ms % step != 0:
        reasons.append("El inicio no coincide con una vela y ese tramo no se rellena.")
        cursor = start_ms + (step - (start_ms % step))
    else:
        cursor = start_ms
    expected: list[int] = []
    while cursor < end_ms and cursor <= now_ms and cursor + step <= end_ms:
        expected.append(cursor)
        cursor += step
    if cursor < end_ms and cursor <= now_ms and cursor + step > end_ms:
        reasons.append("Una vela cruza el cierre de la ventana y queda fuera.")
    if now_ms >= end_ms and expected and expected[-1] + step != end_ms and start_ms % step == 0:
        reasons.append("El cierre de la ventana queda fuera de las velas completas.")
    by_open: dict[int, Candle] = {}
    invalid = 0
    for candle in candles:
        if candle.open_time_ms not in expected:
            continue
        if not _valid_candle(candle):
            invalid += 1
            continue
        current = by_open.get(candle.open_time_ms)
        if current is None or _prefer_candle(candle, current):
            by_open[candle.open_time_ms] = candle
    if invalid:
        reasons.append("Hay velas inválidas y se omitieron.")
    missing = [open_ms for open_ms in expected if open_ms not in by_open]
    if missing:
        reasons.append("Faltan velas dentro de la ventana.")
    used = [by_open[open_ms] for open_ms in expected if open_ms in by_open]
    trade_vwap = (
        _trade_vwap(trades, exchange, market_id, start_ms, end_ms) if trade_tape_complete else None
    )
    if not used and trade_vwap is None:
        note = " ".join(reasons) if reasons else "No hay velas válidas en la ventana."
        return _unavailable(note, expected=len(expected))
    note_parts = list(reasons)
    vwap: Decimal | None = None
    basis: VwapBasis | None = None
    if trade_vwap is not None:
        vwap = trade_vwap
        basis = "trade"
        note_parts.append("El VWAP sale de las operaciones de la ventana.")
    elif used:
        approximated = _candle_vwap(used)
        if approximated is not None:
            vwap = approximated
            basis = "candle_approximation"
            note_parts.append(
                "El VWAP es una aproximación con el precio típico de cada vela, "
                "no el VWAP de cada operación."
            )
    if not used:
        return SessionLevels(
            quality="partial" if reasons else "unavailable",
            vwap=vwap,
            vwap_basis=basis,
            buckets_expected=len(expected),
            buckets_present=0,
            note=" ".join(note_parts) or None,
        )
    ordered = used
    open_price = ordered[0].open
    high = max(candle.high for candle in ordered)
    low = min(candle.low for candle in ordered)
    close = ordered[-1].close
    volume = sum((candle.base_volume for candle in ordered), Decimal(0))
    span = high - low
    range_percent = (span / open_price) * Decimal(100) if open_price != 0 else None
    if reasons:
        quality: Quality = "partial"
    elif now_ms < end_ms:
        quality = "provisional"
    else:
        quality = "complete"
    return SessionLevels(
        quality=quality,
        open=open_price,
        high=high,
        low=low,
        close=close,
        range=span,
        range_percent=range_percent,
        volume=volume,
        vwap=vwap,
        vwap_basis=basis,
        buckets_expected=len(expected),
        buckets_present=len(ordered),
        note=" ".join(note_parts) or None,
    )


def _trade_vwap(
    trades: list[Trade] | tuple[Trade, ...],
    exchange: str,
    market_id: int,
    start_ms: int,
    end_ms: int,
) -> Decimal | None:
    notional = Decimal(0)
    quantity = Decimal(0)
    for trade in trades:
        if trade.exchange != exchange or trade.market_id != market_id:
            continue
        if trade.timestamp_ms < start_ms or trade.timestamp_ms >= end_ms:
            continue
        if not trade.price.is_finite() or not trade.quantity.is_finite() or trade.quantity <= 0:
            continue
        notional += trade.price * trade.quantity
        quantity += trade.quantity
    if quantity == 0:
        return None
    return notional / quantity


def _candle_vwap(candles: list[Candle]) -> Decimal | None:
    notional = Decimal(0)
    quantity = Decimal(0)
    for candle in candles:
        if candle.base_volume <= 0:
            continue
        typical = (candle.high + candle.low + candle.close) / Decimal(3)
        notional += typical * candle.base_volume
        quantity += candle.base_volume
    if quantity == 0:
        return None
    return notional / quantity


def _valid_candle(candle: Candle) -> bool:
    values = (candle.open, candle.high, candle.low, candle.close, candle.base_volume)
    if any(not value.is_finite() for value in values):
        return False
    if candle.base_volume < 0 or candle.high < candle.low:
        return False
    if candle.high < candle.open or candle.high < candle.close:
        return False
    return candle.low <= candle.open and candle.low <= candle.close


def _prefer_candle(candidate: Candle, current: Candle) -> bool:
    candidate_id = candidate.last_trade_id
    current_id = current.last_trade_id
    if candidate_id is not None and current_id is not None and candidate_id != current_id:
        return candidate_id > current_id
    return True


def _next_transition(occurrences: list[SessionOccurrence]) -> SessionTransition | None:
    candidates: list[SessionTransition] = []
    for occurrence in occurrences:
        if occurrence.state == "active":
            candidates.append(
                SessionTransition(
                    window_id=occurrence.window_id,
                    name=occurrence.name,
                    timezone=occurrence.timezone,
                    kind="close",
                    at_ms=occurrence.end_ms,
                )
            )
        elif occurrence.state == "upcoming":
            candidates.append(
                SessionTransition(
                    window_id=occurrence.window_id,
                    name=occurrence.name,
                    timezone=occurrence.timezone,
                    kind="open",
                    at_ms=occurrence.start_ms,
                )
            )
    if not candidates:
        return None
    return min(candidates, key=lambda item: (item.at_ms, item.window_id))


def _unavailable(note: str, *, expected: int = 0) -> SessionLevels:
    return SessionLevels(quality="unavailable", buckets_expected=expected, note=note)


def _empty_snapshot(
    instrument: Instrument,
    profile: MarketProfile | None,
    quote: str | None,
    session_profile: SessionProfile | None,
    availability: ExchangeAvailability,
    reference: ReferenceCalendar,
    *,
    source_note: str,
) -> SessionSnapshot:
    return SessionSnapshot(
        exchange=instrument.exchange,
        market_id=instrument.market_id,
        symbol=instrument.symbol,
        profile=profile,
        quote_asset=quote,
        session_profile=session_profile,
        source_resolution=None,
        source_note=source_note,
        reference_calendar=reference,
        exchange_availability=availability,
        occurrences=[],
        daily=None,
        previous_day=None,
        next_transition=None,
    )


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown timezone '{name}'") from exc


def _millis(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def _assert_default_zones() -> None:
    for window in FX_CASH_PROFILE.windows:
        _zone(window.timezone)


_assert_default_zones()
