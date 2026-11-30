import { describe, expect, it } from "vitest";
import { createMarketSession } from "@/features/market/market-session";
import type { Candle } from "@/types/market";

function candle(overrides: Partial<Candle> = {}): Candle {
  return {
    exchange: "lighter",
    market_id: 1,
    resolution: "1m",
    open_time: "2026-11-30T15:50:00Z",
    open_time_ms: 60_000,
    open: "10",
    high: "11",
    low: "9",
    close: "10.5",
    base_volume: "1",
    quote_volume: "10",
    last_trade_id: 1,
    ...overrides,
  };
}

describe("market session races", () => {
  it("drops history that resolves after a newer instrument selection", () => {
    const session = createMarketSession();
    const first = session.select({ exchange: "lighter", marketId: 1, resolution: "1m" });
    const second = session.select({ exchange: "lighter", marketId: 2, resolution: "1m" });
    expect(session.isCurrent(first.requestId)).toBe(false);
    expect(session.isCurrent(second.requestId)).toBe(true);
    expect(session.acceptCandle(candle({ market_id: 1, close: "1" }))).toBeNull();
    expect(session.acceptCandle(candle({ market_id: 2, close: "2" }))?.close).toBe(2);
  });

  it("drops history that resolves after a newer timeframe selection", () => {
    const session = createMarketSession();
    const minute = session.select({ exchange: "lighter", marketId: 1, resolution: "1m" });
    const hour = session.select({ exchange: "lighter", marketId: 1, resolution: "1h" });
    expect(session.isCurrent(minute.requestId)).toBe(false);
    expect(session.isCurrent(hour.requestId)).toBe(true);
    expect(session.acceptCandle(candle({ resolution: "1m" }))).toBeNull();
    expect(session.acceptCandle(candle({ resolution: "1h", close: "4" }))?.close).toBe(4);
  });

  it("keeps a live candle that arrives while history is loading, including the same open", () => {
    const session = createMarketSession();
    session.select({ exchange: "lighter", marketId: 1, resolution: "1m" });
    const live = session.acceptCandle(candle({ open_time_ms: 120_000, close: "8" }));
    expect(live).not.toBeNull();
    expect(session.pendingBar(60)?.close).toBe(8);
    expect(session.pendingBar(120)?.close).toBe(8);
    expect(session.pendingBar(180)).toBeNull();
  });

  it("ignores candles after the selection is cleared", () => {
    const session = createMarketSession();
    const request = session.select({ exchange: "lighter", marketId: 1, resolution: "1m" });
    session.acceptCandle(candle());
    session.clear();
    expect(session.isCurrent(request.requestId)).toBe(false);
    expect(session.acceptCandle(candle())).toBeNull();
    expect(session.pendingBar(null)).toBeNull();
  });

  it("ignores candles and history after unmount", () => {
    const session = createMarketSession();
    const request = session.select({ exchange: "lighter", marketId: 1, resolution: "1m" });
    session.dispose();
    expect(session.isCurrent(request.requestId)).toBe(false);
    expect(session.acceptCandle(candle())).toBeNull();
    expect(session.pendingBar(null)).toBeNull();
  });
});
