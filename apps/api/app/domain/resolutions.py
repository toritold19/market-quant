"""Candle resolutions shared by providers that speak this interval set.

Lighter's public candle API and candle WebSocket channel both use these values.
"""

RESOLUTION_MS: dict[str, int] = {
    "1m": 60_000,
    "5m": 5 * 60_000,
    "15m": 15 * 60_000,
    "30m": 30 * 60_000,
    "1h": 60 * 60_000,
    "4h": 4 * 60 * 60_000,
    "12h": 12 * 60 * 60_000,
    "1d": 24 * 60 * 60_000,
}

RESOLUTIONS: tuple[str, ...] = tuple(RESOLUTION_MS)
