import { describe, expect, it } from "vitest";
import { buildActivityEvents, formatInZone, overlayLines } from "@/features/market/session-levels";
import type { SessionLevels, SessionSnapshot } from "@/types/market";

function levels(overrides: Partial<SessionLevels> = {}): SessionLevels {
  return {
    quality: "complete" as const,
    open: "100",
    high: "110",
    low: "90",
    close: "105",
    range: "20",
    range_percent: "20",
    volume: "4",
    vwap: "102",
    vwap_basis: "candle_approximation" as const,
    buckets_expected: 4,
    buckets_present: 4,
    note: null,
    ...overrides,
  };
}

function snapshot(): SessionSnapshot {
  return {
    exchange: "lighter",
    market_id: 7,
    symbol: "XAU",
    profile: {
      profile_id: "metal-fx-analytical",
      asset_class: "metal",
      base_asset: "XAU",
      session_profile_id: "fx-cash-analytical",
      reference_calendar_id: null,
    },
    quote_asset: null,
    session_profile: {
      profile_id: "fx-cash-analytical",
      label: "Sesiones analíticas",
      kind: "analytical",
      source: "ventana analítica",
      windows: [],
    },
    source_resolution: "15m",
    source_note: "velas de 15 minutos",
    reference_calendar: { status: "unverified", calendar_id: null, detail: "no verificado" },
    exchange_availability: { status: "active", source: "instrument discovery", detail: "listado" },
    occurrences: [
      {
        window_id: "london",
        name: "Londres",
        timezone: "Europe/London",
        state: "active",
        start_ms: 1_000,
        end_ms: 2_000,
        levels: levels(),
      },
      {
        window_id: "asia",
        name: "Asia",
        timezone: "Asia/Tokyo",
        state: "completed",
        start_ms: 0,
        end_ms: 500,
        levels: levels({ quality: "partial", high: "80", low: "70" }),
      },
    ],
    daily: { timezone: "UTC", start_ms: 0, end_ms: 86_400_000, levels: levels({ open: "101" }) },
    previous_day: {
      timezone: "UTC",
      start_ms: 0,
      end_ms: 1,
      levels: levels({ quality: "partial", high: "200", low: "50" }),
    },
    next_transition: null,
  };
}

describe("session overlays", () => {
  it("draws only the enabled levels that the candles support", () => {
    const lines = overlayLines(snapshot(), ["london-range", "previous-day", "opens"]);
    expect(lines.map((line) => line.title)).toEqual(["Londres máx", "Londres mín", "Londres apertura"]);
  });

  it("labels a candle vwap as an approximation", () => {
    const lines = overlayLines(snapshot(), ["vwap"]);
    expect(lines[0]?.title).toBe("Londres VWAP aprox.");
    expect(lines[0]?.dashed).toBe(true);
  });
});

describe("activity events", () => {
  it("does not emit a breakout without a level and a price", () => {
    const reading = snapshot();
    reading.occurrences[0]!.levels.high = null;
    const events = buildActivityEvents({
      flow: null,
      sessions: reading,
      price: null,
      priceSource: "Last trade",
    });
    expect(events.some((event) => event.label.startsWith("Ruptura"))).toBe(false);
    expect(events.some((event) => event.source === "ventana analítica")).toBe(true);
  });

  it("emits a breakout only when price and level are both present", () => {
    const events = buildActivityEvents({
      flow: null,
      sessions: snapshot(),
      price: "120",
      priceSource: "Last trade",
    });
    const breakout = events.find((event) => event.id === "break-london-high");
    expect(breakout?.evidence).toEqual(["nivel 110", "precio 120", "origen Last trade"]);
    expect(events.some((event) => event.id === "break-asia-high")).toBe(false);
  });
});

describe("zone formatting", () => {
  it("uses the named timezone instead of a fixed offset", () => {
    const stamp = Date.UTC(2026, 0, 15, 18, 0);
    expect(formatInZone(stamp, "UTC")).toContain("18:00");
    expect(formatInZone(stamp, "America/New_York")).not.toContain("18:00");
  });
});
