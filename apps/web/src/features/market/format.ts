import type { Instrument } from "@/types/market";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function chooseInitialInstrument(instruments: Instrument[]): Instrument | null {
  if (instruments.length === 0) return null;
  return [...instruments].sort((left, right) => {
    const byVolume = compareDecimalDesc(left.daily_quote_volume, right.daily_quote_volume);
    if (byVolume !== 0) return byVolume;
    const bySymbol = left.symbol.localeCompare(right.symbol);
    if (bySymbol !== 0) return bySymbol;
    return left.market_id - right.market_id;
  })[0] ?? null;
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
