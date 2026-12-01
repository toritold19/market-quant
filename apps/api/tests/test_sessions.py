"""Analytical session boundaries and candle levels."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.domain.models import Candle, Instrument
from app.domain.sessions import (
    FX_CASH_PROFILE,
    SessionOccurrence,
    SessionProfile,
    SessionSnapshot,
    SessionWindow,
    build_session_snapshot,
    window_bounds,
)
from app.domain.trades import AggressorSide, Trade

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
NOW_MS = int(NOW.timestamp() * 1000)
STEP = 60_000


def _instrument(symbol: str = "XAU", market_id: int = 7) -> Instrument:
    return Instrument(
        exchange="lighter",
        symbol=symbol,
        market_id=market_id,
        kind="perp",
        status="active",
        price_decimals=2,
        size_decimals=4,
        min_base_amount=Decimal("0.001"),
        min_quote_amount=Decimal("10"),
    )


def _candle(
    open_ms: int,
    *,
    price: str = "100",
    high: str | None = None,
    low: str | None = None,
    close: str | None = None,
    volume: str = "2",
    market_id: int = 7,
    resolution: str = "1m",
    last_trade_id: int | None = 1,
) -> Candle:
    return Candle(
        exchange="lighter",
        market_id=market_id,
        resolution=resolution,
        open_time=datetime.fromtimestamp(open_ms / 1000, tz=UTC),
        open_time_ms=open_ms,
        open=Decimal(price),
        high=Decimal(high or price),
        low=Decimal(low or price),
        close=Decimal(close or price),
        base_volume=Decimal(volume),
        quote_volume=Decimal("0"),
        last_trade_id=last_trade_id,
    )


def _fill(start_ms: int, end_ms: int, *, step: int = STEP, price: str = "100") -> list[Candle]:
    candles: list[Candle] = []
    cursor = start_ms
    while cursor < end_ms:
        candles.append(_candle(cursor, price=price, high=price, low=price, close=price))
        cursor += step
    return candles


def _window(window_id: str, **overrides: object) -> SessionWindow:
    values: dict[str, object] = {
        "window_id": window_id,
        "name": window_id,
        "timezone": "UTC",
        "start_hour": 0,
        "start_minute": 0,
        "end_hour": 1,
        "end_minute": 0,
    }
    values.update(overrides)
    return SessionWindow.model_validate(values)


def _profile(*windows: SessionWindow) -> SessionProfile:
    return SessionProfile(
        profile_id="test",
        label="test",
        kind="analytical",
        source="test window",
        windows=windows,
    )


def _named(snapshot: SessionSnapshot, window_id: str, state: str) -> SessionOccurrence:
    return next(
        item for item in snapshot.occurrences if item.window_id == window_id and item.state == state
    )


def test_tokyo_opens_at_nine_local_and_does_not_shift_for_daylight_saving() -> None:
    asia = next(window for window in FX_CASH_PROFILE.windows if window.window_id == "asia")
    assert asia.timezone == "Asia/Tokyo"
    assert (asia.start_hour, asia.start_minute, asia.end_hour, asia.end_minute) == (9, 0, 18, 0)
    winter_day = datetime(2026, 1, 15, tzinfo=ZoneInfo("Asia/Tokyo")).date()
    summer_day = datetime(2026, 7, 15, tzinfo=ZoneInfo("Asia/Tokyo")).date()
    winter = window_bounds(asia, winter_day)
    summer = window_bounds(asia, summer_day)
    winter_open = datetime(2026, 1, 15, 9, tzinfo=ZoneInfo("Asia/Tokyo"))
    winter_close = datetime(2026, 1, 15, 18, tzinfo=ZoneInfo("Asia/Tokyo"))
    summer_open = datetime(2026, 7, 15, 9, tzinfo=ZoneInfo("Asia/Tokyo"))
    summer_close = datetime(2026, 7, 15, 18, tzinfo=ZoneInfo("Asia/Tokyo"))
    assert winter == (
        int(winter_open.timestamp() * 1000),
        int(winter_close.timestamp() * 1000),
    )
    assert summer == (
        int(summer_open.timestamp() * 1000),
        int(summer_close.timestamp() * 1000),
    )
    assert winter_open.utcoffset() == summer_open.utcoffset() == timedelta(hours=9)
    assert winter[0] == int(datetime(2026, 1, 15, 0, tzinfo=UTC).timestamp() * 1000)
    assert winter[1] == int(datetime(2026, 1, 15, 9, tzinfo=UTC).timestamp() * 1000)
    assert summer[0] == int(datetime(2026, 7, 15, 0, tzinfo=UTC).timestamp() * 1000)
    assert summer[1] == int(datetime(2026, 7, 15, 9, tzinfo=UTC).timestamp() * 1000)
    assert winter[1] - winter[0] == 9 * 3_600_000
    assert summer[1] - summer[0] == 9 * 3_600_000


def test_default_windows_follow_local_time_across_dst() -> None:
    london = next(window for window in FX_CASH_PROFILE.windows if window.window_id == "london")
    new_york = next(window for window in FX_CASH_PROFILE.windows if window.window_id == "new_york")
    winter_day = datetime(2026, 1, 15, tzinfo=UTC).date()
    summer_day = datetime(2026, 7, 15, tzinfo=UTC).date()
    winter = window_bounds(london, winter_day)
    summer = window_bounds(london, summer_day)
    winter_open = datetime(2026, 1, 15, 8, tzinfo=ZoneInfo("Europe/London"))
    summer_open = datetime(2026, 7, 15, 8, tzinfo=ZoneInfo("Europe/London"))
    assert winter[0] == int(winter_open.timestamp() * 1000)
    assert summer[0] == int(summer_open.timestamp() * 1000)
    assert summer[0] - winter[0] != 181 * 86_400_000

    spring = window_bounds(new_york, datetime(2026, 3, 7, tzinfo=UTC).date())
    after = window_bounds(new_york, datetime(2026, 3, 9, tzinfo=UTC).date())
    spring_start = datetime(2026, 3, 7, 8, tzinfo=ZoneInfo("America/New_York"))
    after_start = datetime(2026, 3, 9, 8, tzinfo=ZoneInfo("America/New_York"))
    assert spring[0] == int(spring_start.timestamp() * 1000)
    assert after[0] == int(after_start.timestamp() * 1000)
    assert after_start.utcoffset() != spring_start.utcoffset()


def test_midnight_crossing_and_dst_duration() -> None:
    window = _window(
        "night",
        timezone="America/New_York",
        start_hour=22,
        start_minute=0,
        end_hour=6,
        end_minute=0,
    )
    spring = window_bounds(window, datetime(2026, 3, 7, tzinfo=UTC).date())
    fall = window_bounds(window, datetime(2026, 10, 31, tzinfo=UTC).date())
    ordinary = window_bounds(window, datetime(2026, 1, 15, tzinfo=UTC).date())
    assert spring[1] - spring[0] == 7 * 3_600_000
    assert fall[1] - fall[0] == 9 * 3_600_000
    assert ordinary[1] - ordinary[0] == 8 * 3_600_000
    inside = spring[0] + 3_600_000
    assert spring[0] <= inside < spring[1]


def test_an_instrument_without_a_profile_has_no_sessions() -> None:
    snapshot = build_session_snapshot(
        _instrument(symbol="ETH", market_id=1),
        [],
        now_ms=NOW_MS,
        resolution="15m",
    )
    assert snapshot.profile is None
    assert snapshot.occurrences == []
    assert snapshot.reference_calendar.status == "unverified"
    assert snapshot.exchange_availability.status == "active"
    assert all(item.state in {"upcoming", "active", "completed"} for item in snapshot.occurrences)


def test_xau_session_is_provisional_while_active_and_complete_after_it_ends() -> None:
    window = next(item for item in FX_CASH_PROFILE.windows if item.window_id == "london")
    day = datetime(2026, 1, 15, tzinfo=ZoneInfo("Europe/London")).date()
    start_ms, end_ms = window_bounds(window, day)
    candles = _fill(start_ms, end_ms, step=900_000, price="100")
    for index, candle in enumerate(candles):
        candles[index] = _candle(
            candle.open_time_ms,
            price="100",
            high="110" if index in {1, len(candles) - 1} else "101",
            low="90" if index == 2 else "99",
            close="105" if index == len(candles) - 1 else "100",
            volume="2",
            resolution="15m",
        )
    active = build_session_snapshot(
        _instrument(),
        candles,
        now_ms=start_ms + 30 * 60_000,
        resolution="15m",
    )
    london = _named(active, "london", "active")
    assert london.levels.quality == "provisional"
    assert london.levels.open == Decimal("100")
    assert london.levels.high == Decimal("110")
    assert london.levels.low == Decimal("90")
    assert london.levels.vwap_basis == "candle_approximation"
    assert london.levels.volume == Decimal("6")
    assert london.levels.close == Decimal("100")

    done = build_session_snapshot(
        _instrument(),
        candles,
        now_ms=end_ms,
        resolution="15m",
    )
    completed = _named(done, "london", "completed")
    assert completed.levels.quality == "complete"
    assert completed.levels.close == Decimal("105")
    assert completed.levels.high == Decimal("110")
    assert completed.levels.low == Decimal("90")
    assert completed.levels.range == Decimal("20")
    assert completed.start_ms == start_ms
    upcoming = _named(done, "london", "upcoming")
    assert upcoming.levels.quality == "unavailable"
    assert upcoming.levels.open is None


def test_missing_candles_are_partial_and_not_filled() -> None:
    window = next(item for item in FX_CASH_PROFILE.windows if item.window_id == "london")
    day = datetime(2026, 1, 15, tzinfo=ZoneInfo("Europe/London")).date()
    start_ms, end_ms = window_bounds(window, day)
    candles = [
        _candle(open_ms, resolution="15m", volume="2")
        for open_ms in range(start_ms, end_ms, 900_000)
        if open_ms != start_ms + 900_000
    ]
    snapshot = build_session_snapshot(
        _instrument(),
        candles,
        now_ms=end_ms,
        resolution="15m",
    )
    london = _named(snapshot, "london", "completed")
    assert london.levels.quality == "partial"
    assert london.levels.buckets_present == london.levels.buckets_expected - 1
    assert london.levels.volume == Decimal(london.levels.buckets_present * 2)
    assert "Faltan velas" in (london.levels.note or "")


def test_candles_outside_the_utc_day_and_other_markets_are_ignored() -> None:
    day = int(datetime(2026, 1, 15, tzinfo=UTC).timestamp() * 1000)
    candles = [
        _candle(day - 3_600_000, high="500", low="1", price="10", close="10", resolution="1h"),
        _candle(day, high="12", low="11", price="11", close="12", resolution="1h"),
        _candle(day, high="80", low="1", price="10", close="10", resolution="1h", market_id=99),
    ]
    snapshot = build_session_snapshot(
        _instrument(symbol="ETH"),
        candles,
        now_ms=day + 3_600_000,
        resolution="1h",
    )
    assert snapshot.daily is not None
    assert snapshot.daily.levels.high == Decimal("12")
    assert snapshot.daily.levels.quality == "partial"


def test_trade_vwap_is_used_only_when_the_tape_is_complete() -> None:
    window = next(item for item in FX_CASH_PROFILE.windows if item.window_id == "london")
    day = datetime(2026, 1, 15, tzinfo=ZoneInfo("Europe/London")).date()
    start_ms, end_ms = window_bounds(window, day)
    candles = [
        _candle(open_ms, price="10", high="10", low="10", close="10", volume="1", resolution="15m")
        for open_ms in range(start_ms, end_ms, 900_000)
    ]
    trades = [
        Trade(
            exchange="lighter",
            market_id=7,
            instrument="XAU",
            trade_id="a",
            timestamp_ms=start_ms + 1_000,
            price=Decimal("10"),
            quantity=Decimal("1"),
            aggressor_side=AggressorSide.BUY,
        ),
        Trade(
            exchange="lighter",
            market_id=7,
            instrument="XAU",
            trade_id="b",
            timestamp_ms=start_ms + 2_000,
            price=Decimal("20"),
            quantity=Decimal("1"),
            aggressor_side=AggressorSide.SELL,
        ),
        Trade(
            exchange="lighter",
            market_id=8,
            instrument="ETH",
            trade_id="other",
            timestamp_ms=start_ms + 2_000,
            price=Decimal("99"),
            quantity=Decimal("5"),
            aggressor_side=AggressorSide.BUY,
        ),
    ]
    exact = build_session_snapshot(
        _instrument(),
        candles,
        now_ms=end_ms,
        resolution="15m",
        trades=trades,
        trade_tape_complete=True,
    )
    london = _named(exact, "london", "completed")
    assert london.levels.vwap == Decimal("15")
    assert london.levels.vwap_basis == "trade"
    approximate = build_session_snapshot(
        _instrument(),
        candles,
        now_ms=end_ms,
        resolution="15m",
        trades=trades,
        trade_tape_complete=False,
    )
    labeled = _named(approximate, "london", "completed")
    assert labeled.levels.vwap_basis == "candle_approximation"
    assert labeled.levels.vwap == Decimal("10")


def test_rollover_keeps_sessions_on_their_own_instrument() -> None:
    window = next(item for item in FX_CASH_PROFILE.windows if item.window_id == "asia")
    day = datetime(2026, 1, 15, tzinfo=ZoneInfo("Asia/Tokyo")).date()
    start_ms, end_ms = window_bounds(window, day)
    candles = [
        _candle(open_ms, price="40", high="40", low="40", close="40", resolution="15m", market_id=7)
        for open_ms in range(start_ms, end_ms, 900_000)
    ]
    candles.append(
        _candle(start_ms, price="2", high="9", low="1", close="2", resolution="15m", market_id=1)
    )
    first = build_session_snapshot(_instrument(), candles, now_ms=end_ms, resolution="15m")
    asia = _named(first, "asia", "completed")
    assert asia.levels.high == Decimal("40")
    other = build_session_snapshot(
        _instrument(symbol="ETH", market_id=1),
        candles,
        now_ms=end_ms,
        resolution="15m",
    )
    assert other.occurrences == []
    assert other.profile is None
    assert first.market_id != other.market_id


def test_outside_every_window_the_perpetual_stays_listed_active() -> None:
    # 23:00 UTC sits after the New York close and before the next Tokyo open.
    now = datetime(2026, 1, 15, 23, 0, tzinfo=UTC)
    stamp = int(now.timestamp() * 1000)
    snapshot = build_session_snapshot(_instrument(), [], now_ms=stamp, resolution="15m")
    assert snapshot.exchange_availability.status == "active"
    assert snapshot.reference_calendar.status == "unverified"
    assert all(item.state != "active" for item in snapshot.occurrences)
    assert {item.state for item in snapshot.occurrences} <= {"completed", "upcoming"}
    assert snapshot.next_transition is not None
    assert snapshot.next_transition.kind == "open"
