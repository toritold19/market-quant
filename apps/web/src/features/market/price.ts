export type PriceSource = "last_trade" | "candle_close" | "snapshot";

export type DisplayedPrice = {
  price: string | null;
  source: PriceSource | null;
};

/**
 * A live last-trade price wins. Candle close is the fallback. The discovery
 * snapshot is used only when neither live value exists. Candle close is never
 * treated as a last-trade price.
 */
export function selectDisplayedPrice(input: {
  lastTradePrice: string | null;
  candleClose: string | null;
  snapshotLastTradePrice: string | null;
}): DisplayedPrice {
  if (isPrice(input.lastTradePrice)) {
    return { price: input.lastTradePrice, source: "last_trade" };
  }
  if (isPrice(input.candleClose)) {
    return { price: input.candleClose, source: "candle_close" };
  }
  if (isPrice(input.snapshotLastTradePrice)) {
    return { price: input.snapshotLastTradePrice, source: "snapshot" };
  }
  return { price: null, source: null };
}

export function priceSourceLabel(source: PriceSource | null): string {
  if (source === "last_trade" || source === "snapshot") return "Last trade";
  if (source === "candle_close") return "Candle close";
  return "Last";
}

function isPrice(value: string | null): value is string {
  return value !== null && value !== "";
}
