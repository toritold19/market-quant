import { describe, expect, it } from "vitest";
import { priceSourceLabel, selectDisplayedPrice } from "@/features/market/price";

describe("displayed price", () => {
  it("prefers a live last trade over the candle close", () => {
    expect(
      selectDisplayedPrice({
        lastTradePrice: "11",
        candleClose: "10",
        snapshotLastTradePrice: "9",
      }),
    ).toEqual({ price: "11", source: "last_trade" });
  });

  it("falls back to the candle close when no live trade price exists", () => {
    expect(
      selectDisplayedPrice({
        lastTradePrice: null,
        candleClose: "10",
        snapshotLastTradePrice: "9",
      }),
    ).toEqual({ price: "10", source: "candle_close" });
    expect(priceSourceLabel("candle_close")).toBe("Candle close");
  });

  it("uses the discovery snapshot only before a candle close", () => {
    expect(
      selectDisplayedPrice({
        lastTradePrice: null,
        candleClose: null,
        snapshotLastTradePrice: "9",
      }),
    ).toEqual({ price: "9", source: "snapshot" });
    expect(priceSourceLabel("snapshot")).toBe("Last trade");
  });
});
