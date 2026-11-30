import {
  TickMarkType,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import type { Candle } from "@/types/market";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export type ChartBar = {
  time: UTCTimestamp;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

export function toChartBar(candle: Candle): ChartBar | null {
  const time = Math.floor(candle.open_time_ms / 1000);
  const open = Number(candle.open);
  const high = Number(candle.high);
  const low = Number(candle.low);
  const close = Number(candle.close);
  const volume = Number(candle.base_volume);
  if (![time, open, high, low, close, volume].every(Number.isFinite) || time <= 0) {
    return null;
  }
  return { time: time as UTCTimestamp, open, high, low, close, volume };
}

export function canApplyBar(lastTime: number | null, time: number): boolean {
  return lastTime === null || time >= lastTime;
}

export function formatUtcTick(time: Time, tickMarkType: TickMarkType): string {
  if (typeof time !== "number") return "";
  const date = new Date(time * 1000);
  const hours = pad(date.getUTCHours());
  const minutes = pad(date.getUTCMinutes());
  const day = date.getUTCDate();
  const month = MONTHS[date.getUTCMonth()] ?? "";
  if (tickMarkType === TickMarkType.Year) return String(date.getUTCFullYear());
  if (tickMarkType === TickMarkType.Month) return month;
  if (tickMarkType === TickMarkType.DayOfMonth) return `${day} ${month}`;
  if (tickMarkType === TickMarkType.TimeWithSeconds) {
    return `${hours}:${minutes}:${pad(date.getUTCSeconds())}`;
  }
  if (tickMarkType === TickMarkType.Time) return `${hours}:${minutes}`;
  return `${day} ${month} ${date.getUTCFullYear()}`;
}

export function formatCrosshairTime(time: Time): string {
  if (typeof time !== "number") return "";
  const date = new Date(time * 1000);
  const month = MONTHS[date.getUTCMonth()] ?? "";
  return `${date.getUTCDate()} ${month} ${date.getUTCFullYear()} ${pad(date.getUTCHours())}:${pad(date.getUTCMinutes())} UTC`;
}

export function priceMinMove(decimals: number): number {
  if (decimals <= 0) return 1;
  return Number(`1e-${decimals}`);
}

function pad(value: number): string {
  return String(value).padStart(2, "0");
}
