import { describe, expect, it } from "vitest";
import { buildActivityEvents, formatInZone, overlayLines, sessionBands, sessionRange } from "@/features/market/session-levels";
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

  it("labels UTC day levels without calling them a trading day", () => {
    const reading = snapshot();
    reading.previous_day!.levels.quality = "complete";
    const lines = overlayLines(reading, ["daily-open", "previous-day"]);
    expect(lines.map((line) => line.title)).toEqual(["Apertura UTC", "Máximo UTC", "Mínimo UTC"]);
  });

  it("labels a candle vwap as an approximation", () => {
    const lines = overlayLines(snapshot(), ["vwap"]);
    expect(lines[0]?.title).toBe("Londres VWAP aprox.");
    expect(lines[0]?.dashed).toBe(true);
  });
});

function reading(price: string | null, memory: ReturnType<typeof buildActivityEvents>["memory"] | null, nowMs: number, instrumentKey = "lighter:7") {
  return buildActivityEvents({
    flow: null,
    sessions: snapshot(),
    price,
    priceSource: "Last trade",
    instrumentKey,
    nowMs,
    memory,
  });
}

describe("activity events", () => {
  it("does not emit a breakout without a level and a price", () => {
    const source = snapshot();
    source.occurrences[0]!.levels.high = null;
    const result = buildActivityEvents({
      flow: null,
      sessions: source,
      price: null,
      priceSource: "Last trade",
      instrumentKey: "lighter:7",
      nowMs: 50_000,
      memory: null,
    });
    expect(result.events.some((event) => event.label.startsWith("Ruptura"))).toBe(false);
    expect(result.events.some((event) => event.label.startsWith("Precio por"))).toBe(false);
    expect(result.events.some((event) => event.source === "ventana analítica")).toBe(true);
  });

  it("states the current condition when the cross was not observed", () => {
    const result = reading("120", null, 50_000);
    const mark = result.events.find((event) => event.id === "break-london:1000:high");
    expect(mark?.label).toBe("Precio por encima del máximo de Londres");
    expect(mark?.timestampMs).toBeNull();
    expect(mark?.evidence).toContain("la hora del cruce no está en los datos");
    expect(result.events.some((event) => event.timestampMs === 1_000 && event.id.startsWith("break-"))).toBe(false);
    expect(result.events.some((event) => event.id.includes("asia"))).toBe(true);
    expect(result.events.some((event) => event.id.startsWith("break-asia"))).toBe(false);
  });

  it("records the observation time of a cross and does not duplicate it", () => {
    const inside = reading("100", null, 10_000);
    expect(inside.events.some((event) => event.id === "break-london:1000:high")).toBe(false);
    const crossed = reading("120", inside.memory, 20_000);
    const mark = crossed.events.find((event) => event.id === "break-london:1000:high");
    expect(mark?.label).toBe("Ruptura del máximo de Londres");
    expect(mark?.timestampMs).toBe(20_000);
    const again = reading("121", crossed.memory, 30_000);
    const marks = again.events.filter((event) => event.id === "break-london:1000:high");
    expect(marks).toHaveLength(1);
    expect(marks[0]?.timestampMs).toBe(20_000);
  });

  it("resets remembered crosses when the instrument changes", () => {
    const inside = reading("100", null, 10_000);
    const crossed = reading("120", inside.memory, 20_000);
    const next = reading("120", crossed.memory, 90_000, "lighter:9");
    const mark = next.events.find((event) => event.id === "break-london:1000:high");
    expect(mark?.label).toBe("Precio por encima del máximo de Londres");
    expect(mark?.timestampMs).toBeNull();
  });
});

describe("session bands", () => {
  const tokyo = {
    window_id: "asia",
    name: "Asia",
    timezone: "Asia/Tokyo",
    start_hour: 9,
    start_minute: 0,
    end_hour: 18,
    end_minute: 0,
  };

  it("places Tokyo from 09:00 to 18:00 local, which is 00:00 to 09:00 UTC", () => {
    const from = Date.UTC(2026, 0, 15, 0, 0);
    const bands = sessionBands([tokyo], from, Date.UTC(2026, 0, 15, 12, 0));
    const band = bands.find((item) => item.startSec === from / 1000);
    expect(band?.name).toBe("Asia");
    expect(band?.endSec).toBe(Date.UTC(2026, 0, 15, 9, 0) / 1000);
  });

  it("reads the box from candles inside the window and does not invent one", () => {
    const range = sessionRange(
      [
        { time: 50, high: 12, low: 9 },
        { time: 100, high: 15, low: 11 },
        { time: 200, high: 8, low: 7 },
      ],
      100,
      200,
    );
    expect(range).toEqual({ high: 15, low: 11 });
    expect(sessionRange([{ time: 10, high: 1, low: 1 }], 100, 200)).toBeNull();
  });

  it("keeps the Tokyo UTC span in July", () => {
    const from = Date.UTC(2026, 6, 15, 0, 0);
    const bands = sessionBands([tokyo], from, Date.UTC(2026, 6, 15, 10, 0));
    const band = bands.find((item) => item.startSec === from / 1000);
    expect(band?.endSec).toBe(Date.UTC(2026, 6, 15, 9, 0) / 1000);
  });
});

describe("zone formatting", () => {
  it("uses the named timezone instead of a fixed offset", () => {
    const stamp = Date.UTC(2026, 0, 15, 18, 0);
    expect(formatInZone(stamp, "UTC")).toContain("18:00");
    expect(formatInZone(stamp, "America/New_York")).not.toContain("18:00");
  });
});
