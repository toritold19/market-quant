import { describe, expect, it } from "vitest";
import { acceptMarketFlow, displayMetric } from "@/features/market/flow-view";
import type { MarketFlow } from "@/types/market";

function flow(marketId: number): MarketFlow {
  return {
    exchange: "lighter",
    market_id: marketId,
    instrument: "ETH",
    last_trade_price: "10",
    feed_status: "live",
    volume: { status: "live", unit: "base", windows: [], activity: null },
    large_trades: {
      status: "live",
      threshold: null,
      threshold_kind: null,
      sample_size: 0,
      minimum_sample: 20,
      percentile: null,
      trades: [],
    },
    liquidity: {
      status: "live",
      unit: "base",
      best_bid: null,
      best_ask: null,
      spread: null,
      mid_price: null,
      ranges: [],
    },
    sweeps: { status: "live", window_ms: 1000, events: [] },
    absorption: { status: "live", window_ms: 5000, events: [] },
    delta: {
      status: "live",
      cvd_status: "live",
      window_ms: 60000,
      unit: "base",
      delta: null,
      buy_quantity: null,
      sell_quantity: null,
      known_side_percent: null,
      cvd: null,
      cvd_points: [],
    },
  };
}

describe("market flow selection", () => {
  it("keeps the selected instrument and drops another market", () => {
    const selected = { exchange: "lighter", marketId: 1 };
    expect(acceptMarketFlow(flow(1), selected)?.market_id).toBe(1);
    expect(acceptMarketFlow(flow(2), selected)).toBeNull();
    expect(acceptMarketFlow(flow(1), null)).toBeNull();
  });

  it("does not replace a missing or hidden value with zero", () => {
    expect(displayMetric(null, "live")).toBeNull();
    expect(displayMetric(undefined, "stale")).toBeNull();
    expect(displayMetric("4.25", "stale")).toBe("4.25");
    expect(displayMetric("4.25", "unavailable")).toBeNull();
    expect(displayMetric("4.25", "initializing")).toBeNull();
    expect(displayMetric("4.25", "invalid")).toBeNull();
    expect(displayMetric("0", "live")).toBe("0");
  });
});
