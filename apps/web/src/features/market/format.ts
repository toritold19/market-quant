import type { Instrument, InstrumentPreference } from "@/types/market";

const QUOTE_SUFFIXES = new Set(["USD", "EUR", "GBP", "JPY", "USDT", "USDC", "BTC"]);

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/**
 * Pick the initial instrument. A configured exchange and symbol win when that
 * market is in the catalog. Otherwise the choice does not compare volumes
 * denominated in different quote assets.
 *
 * `daily_quote_volume` is the quote asset identified by `quote_asset_id`.
 * Lighter's order book details do not include a verified USD-equivalent
 * volume, so cross-quote amounts are not ranked against each other. Volumes
 * are compared only inside one `(exchange, quote_asset_id)` group. The group
 * with the most instruments is used; equal-sized groups break the tie by
 * quote asset id, not by volume. Instruments with no quote asset id are not
 * volume-ranked.
 */
export function chooseInitialInstrument(
  instruments: Instrument[],
  preference?: InstrumentPreference | null,
): Instrument | null {
  if (preference?.exchange && preference.symbol) {
    const preferred = choosePreferred(instruments, preference);
    if (preferred) return preferred;
  }
  if (instruments.length === 0) return null;
  const groups = new Map<string, Instrument[]>();
  const ungrouped: Instrument[] = [];
  for (const instrument of instruments) {
    const key = quoteGroupKey(instrument);
    if (key === null) {
      ungrouped.push(instrument);
      continue;
    }
    const group = groups.get(key) ?? [];
    group.push(instrument);
    groups.set(key, group);
  }
  const grouped = [...groups.entries()];
  if (grouped.length === 0) {
    return [...ungrouped].sort(byIdentity)[0] ?? null;
  }
  grouped.sort((left, right) => {
    if (right[1].length !== left[1].length) return right[1].length - left[1].length;
    const byQuote = (left[1][0]?.quote_asset_id ?? 0) - (right[1][0]?.quote_asset_id ?? 0);
    if (byQuote !== 0) return byQuote;
    return left[0].localeCompare(right[0]);
  });
  return highestVolume(grouped[0][1]);
}

function choosePreferred(
  instruments: Instrument[],
  preference: InstrumentPreference,
): Instrument | null {
  const matches = instruments.filter(
    (instrument) =>
      instrument.exchange === preference.exchange &&
      symbolMatches(instrument.symbol, preference.symbol),
  );
  if (matches.length === 0) return null;
  const perps = matches.filter((instrument) => instrument.kind === "perp");
  const pool = perps.length > 0 ? perps : matches;
  return [...pool].sort((left, right) => {
    const bySymbol = left.symbol.localeCompare(right.symbol);
    if (bySymbol !== 0) return bySymbol;
    return left.market_id - right.market_id;
  })[0] ?? null;
}

export function symbolMatches(symbol: string, token: string): boolean {
  if (!symbol || !token) return false;
  const upper = symbol.toUpperCase();
  const wanted = token.toUpperCase();
  if (upper === wanted) return true;
  const parts = upper.split(/[^A-Za-z0-9]+/).filter((part) => part.length > 0);
  if (parts[0] === wanted) return true;
  if (upper.startsWith(wanted) && QUOTE_SUFFIXES.has(upper.slice(wanted.length))) return true;
  return false;
}

function quoteGroupKey(instrument: Instrument): string | null {
  const quote = instrument.quote_asset_id;
  if (quote === null || quote === undefined || !Number.isInteger(quote)) return null;
  return `${instrument.exchange}:${quote}`;
}

function highestVolume(instruments: Instrument[]): Instrument | null {
  return [...instruments].sort((left, right) => {
    const byVolume = compareDecimalDesc(left.daily_quote_volume, right.daily_quote_volume);
    if (byVolume !== 0) return byVolume;
    return byIdentity(left, right);
  })[0] ?? null;
}

function byIdentity(left: Instrument, right: Instrument): number {
  const bySymbol = left.symbol.localeCompare(right.symbol);
  if (bySymbol !== 0) return bySymbol;
  if (left.market_id !== right.market_id) return left.market_id - right.market_id;
  return left.exchange.localeCompare(right.exchange);
}

export function formatPrice(value: string, decimals: number): string {
  const negative = value.startsWith("-");
  const unsigned = negative ? value.slice(1) : value;
  const [wholeRaw, fractionRaw = ""] = unsigned.split(".");
  const whole = wholeRaw === "" ? "0" : wholeRaw;
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const safeDecimals = Math.max(0, decimals);
  const body =
    safeDecimals > 0
      ? `${grouped}.${fractionRaw.padEnd(safeDecimals, "0").slice(0, safeDecimals)}`
      : grouped;
  return negative ? `-${body}` : body;
}

export function formatPercent(value: string): string {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return value;
  const sign = amount > 0 ? "+" : "";
  return `${sign}${amount.toFixed(2)}%`;
}

export function formatUtcStamp(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const day = String(date.getUTCDate()).padStart(2, "0");
  const month = MONTHS[date.getUTCMonth()] ?? "";
  const hours = String(date.getUTCHours()).padStart(2, "0");
  const minutes = String(date.getUTCMinutes()).padStart(2, "0");
  return `${day} ${month} ${date.getUTCFullYear()} ${hours}:${minutes} UTC`;
}

export function kindLabel(kind: string): string {
  if (kind === "perp") return "Perp";
  if (kind === "spot") return "Spot";
  return kind;
}

function compareDecimalDesc(left: string | null, right: string | null): number {
  const a = Number(left ?? "0");
  const b = Number(right ?? "0");
  if (!Number.isFinite(a) && !Number.isFinite(b)) return 0;
  if (!Number.isFinite(a)) return 1;
  if (!Number.isFinite(b)) return -1;
  if (a === b) return 0;
  return b > a ? 1 : -1;
}
