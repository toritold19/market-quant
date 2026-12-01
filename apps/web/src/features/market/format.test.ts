import { describe, expect, it } from "vitest";
import { TickMarkType, type UTCTimestamp } from "lightweight-charts";
import { canApplyBar, formatUtcTick, toChartBar } from "@/features/chart/bars";
import { chooseInitialInstrument, formatPercent, formatPrice, symbolMatches } from "@/features/market/format";
import type { Candle, Instrument } from "@/types/market";

function instrument(overrides: Partial<Instrument>): Instrument {
  return {
    exchange: "lighter",
    symbol: "SAMPLE",
    market_id: 1,
    kind: "perp",
    status: "active",
    price_decimals: 2,
    size_decimals: 2,
    quote_asset_id: 3,
    min_base_amount: "1",
    min_quote_amount: "1",
    last_trade_price: "10",
    daily_quote_volume: "0",
    daily_base_volume: "0",
    daily_price_change: null,
    hidden: false,
    ...overrides,
  };
}

describe("instrument selection", () => {
  it("picks the highest daily quote volume without a fixed symbol", () => {
    const selected = chooseInitialInstrument([
      instrument({ symbol: "ALPHA", market_id: 2, daily_quote_volume: "5" }),
      instrument({ symbol: "BETA", market_id: 9, daily_quote_volume: "40" }),
      instrument({ symbol: "GAMMA", market_id: 3, daily_quote_volume: "40" }),
    ]);
    expect(selected?.symbol).toBe("BETA");
  });

  it("breaks volume ties by symbol", () => {
    const selected = chooseInitialInstrument([
      instrument({ symbol: "ZULU", market_id: 2, daily_quote_volume: "8" }),
      instrument({ symbol: "ALPHA", market_id: 4, daily_quote_volume: "8" }),
    ]);
    expect(selected?.symbol).toBe("ALPHA");
  });

  it("does not rank a larger volume denominated in a different quote asset", () => {
    const selected = chooseInitialInstrument([
      instrument({
        symbol: "USDC-A",
        market_id: 1,
        quote_asset_id: 3,
        daily_quote_volume: "10",
      }),
      instrument({
        symbol: "USDC-B",
        market_id: 2,
        quote_asset_id: 3,
        daily_quote_volume: "50",
      }),
      instrument({
        symbol: "BTC-QUOTE",
        market_id: 3,
        quote_asset_id: 1,
        daily_quote_volume: "1000000",
      }),
    ]);
    expect(selected?.symbol).toBe("USDC-B");
  });

  it("breaks equal-sized quote groups by quote id, not by volume", () => {
    const selected = chooseInitialInstrument([
      instrument({
        symbol: "SMALL",
        market_id: 1,
        quote_asset_id: 1,
        daily_quote_volume: "1",
      }),
      instrument({
        symbol: "HUGE",
        market_id: 2,
        quote_asset_id: 2,
        daily_quote_volume: "999999",
      }),
    ]);
    expect(selected?.symbol).toBe("SMALL");
  });

  it("prefers the configured symbol and ignores a market id", () => {
    const selected = chooseInitialInstrument(
      [
        instrument({ symbol: "ETH", market_id: 92, daily_quote_volume: "1000" }),
        instrument({ symbol: "XAU-USD", market_id: 7, daily_quote_volume: "1" }),
      ],
      { exchange: "lighter", symbol: "XAU" },
    );
    expect(selected?.market_id).toBe(7);
    expect(symbolMatches("XAUUSD", "XAU")).toBe(true);
    expect(symbolMatches("XAUSTR", "XAU")).toBe(false);
  });

  it("keeps the volume fallback when the preferred symbol is missing", () => {
    const selected = chooseInitialInstrument(
      [instrument({ symbol: "BETA", market_id: 4, daily_quote_volume: "9" })],
      { exchange: "lighter", symbol: "XAU" },
    );
    expect(selected?.symbol).toBe("BETA");
  });

  it("does not rank instruments whose quote asset is unknown", () => {
    const selected = chooseInitialInstrument([
      instrument({
        symbol: "ZULU",
        market_id: 2,
        quote_asset_id: null,
        daily_quote_volume: "1000",
      }),
      instrument({
        symbol: "ALPHA",
        market_id: 4,
        quote_asset_id: null,
        daily_quote_volume: "1",
      }),
    ]);
    expect(selected?.symbol).toBe("ALPHA");
  });
});

describe("price formatting", () => {
  it("keeps the requested number of decimals", () => {
    expect(formatPrice("7338.8", 1)).toBe("7,338.8");
    expect(formatPrice("10.000000", 6)).toBe("10.000000");
    expect(formatPrice("2.8118", 4)).toBe("2.8118");
  });

  it("formats a signed percent", () => {
    expect(formatPercent("-1.962")).toBe("-1.96%");
    expect(formatPercent("3.2")).toBe("+3.20%");
  });
});

describe("chart bars", () => {
  const candle: Candle = {
    exchange: "lighter",
    market_id: 4,
    resolution: "1m",
    open_time: "2026-11-30T15:50:00Z",
    open_time_ms: 1_796_000_000_000,
    open: "10.5",
    high: "11",
    low: "10",
    close: "10.25",
    base_volume: "2",
    quote_volume: "21",
    last_trade_id: 8,
  };

  it("converts millisecond opens to unix seconds", () => {
    expect(toChartBar(candle)).toMatchObject({
      time: 1_796_000_000,
      open: 10.5,
      close: 10.25,
      volume: 2,
    });
  });

  it("replaces the current bar and ignores older ones", () => {
    expect(canApplyBar(100, 100)).toBe(true);
    expect(canApplyBar(100, 160)).toBe(true);
    expect(canApplyBar(100, 40)).toBe(false);
  });

  it("formats axis ticks in UTC", () => {
    const stamp = (Date.UTC(2026, 10, 30, 15, 50) / 1000) as UTCTimestamp;
    expect(formatUtcTick(stamp, TickMarkType.Time)).toBe("15:50");
    expect(formatUtcTick(stamp, TickMarkType.DayOfMonth)).toBe("30 Nov");
  });
});
