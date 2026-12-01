import type { MarketFlow, SessionLevels, SessionSnapshot } from "@/types/market";

export type OverlayId =
  | "asia-range"
  | "london-range"
  | "newyork-range"
  | "opens"
  | "daily-open"
  | "previous-day"
  | "vwap";

export type ChartPriceLine = {
  id: string;
  price: number;
  color: string;
  title: string;
  dashed?: boolean;
};

export type ActivityEvent = {
  id: string;
  timestampMs: number | null;
  label: string;
  source: string;
  evidence: string[];
  tone: string;
};

export type CrossingTrack = {
  outside: boolean;
  crossedAtMs: number | null;
};

export type CrossingMemory = {
  instrumentKey: string;
  tracks: Record<string, CrossingTrack>;
};

export type ChartSessionBand = {
  id: string;
  name: string;
  startSec: number;
  endSec: number;
  color: string;
  labelColor: string;
  stroke: string;
};

export type SessionBar = {
  time: number;
  high: number;
  low: number;
};

export type SessionClock = {
  window_id: string;
  name: string;
  timezone: string;
  start_hour: number;
  start_minute: number;
  end_hour: number;
  end_minute: number;
};

export const OVERLAY_TOGGLES: { id: OverlayId; label: string }[] = [
  { id: "asia-range", label: "Asia" },
  { id: "london-range", label: "Londres" },
  { id: "newyork-range", label: "Nueva York" },
  { id: "opens", label: "Aperturas" },
  { id: "daily-open", label: "Apertura UTC" },
  { id: "previous-day", label: "Día UTC anterior" },
  { id: "vwap", label: "VWAP" },
];

const ASIA = "#8aa0b8";
const LONDON = "#c4a574";
const NEW_YORK = "#7d9a8a";
const DAILY = "#d9d6c8";
const PREVIOUS = "#8a8880";
const VWAP = "#9a8fbf";

const RANGE_COLOR: Record<string, string> = {
  asia: ASIA,
  london: LONDON,
  new_york: NEW_YORK,
};

const BAND_STYLE: Record<string, { color: string; labelColor: string; stroke: string }> = {
  asia: { color: "rgba(18, 92, 78, 0.22)", labelColor: "#b7ebe0", stroke: "rgba(120, 196, 176, 0.9)" },
  london: { color: "rgba(70, 78, 40, 0.2)", labelColor: "#e6e0c4", stroke: "rgba(196, 186, 120, 0.9)" },
  new_york: { color: "rgba(120, 42, 48, 0.22)", labelColor: "#f0b8b4", stroke: "rgba(214, 96, 96, 0.95)" },
};

const DRAWABLE = new Set(["complete", "provisional"]);

export function formatInZone(timestampMs: number, timeZone: string): string {
  const date = new Date(timestampMs);
  if (Number.isNaN(date.getTime())) return "—";
  try {
    return new Intl.DateTimeFormat("es", {
      timeZone,
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).format(date);
  } catch {
    return `${date.toISOString().slice(0, 16)}Z`;
  }
}

export function browserTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

export function overlayLines(snapshot: SessionSnapshot | null, enabled: readonly OverlayId[]): ChartPriceLine[] {
  if (!snapshot) return [];
  const lines: ChartPriceLine[] = [];
  const wanted = new Set(enabled);
  if (wanted.has("asia-range")) pushRange(lines, snapshot, "asia", "Asia");
  if (wanted.has("london-range")) pushRange(lines, snapshot, "london", "Londres");
  if (wanted.has("newyork-range")) pushRange(lines, snapshot, "new_york", "Nueva York");
  if (wanted.has("opens")) {
    for (const occurrence of currentOccurrences(snapshot)) {
      pushLevel(lines, `${occurrence.window_id}-open`, occurrence.levels, "open", {
        color: RANGE_COLOR[occurrence.window_id] ?? DAILY,
        title: `${occurrence.name} apertura`,
      });
    }
  }
  if (wanted.has("daily-open")) {
    pushLevel(lines, "daily-open", snapshot.daily?.levels, "open", {
      color: DAILY,
      title: "Apertura UTC",
    });
  }
  if (wanted.has("previous-day") && snapshot.previous_day?.levels.quality === "complete") {
    pushLevel(lines, "pdh", snapshot.previous_day.levels, "high", {
      color: PREVIOUS,
      title: "Máximo UTC",
      dashed: true,
    });
    pushLevel(lines, "pdl", snapshot.previous_day.levels, "low", {
      color: PREVIOUS,
      title: "Mínimo UTC",
      dashed: true,
    });
  }
  if (wanted.has("vwap")) {
    for (const occurrence of currentOccurrences(snapshot)) {
      const basis = occurrence.levels.vwap_basis;
      const title =
        basis === "candle_approximation" ? `${occurrence.name} VWAP aprox.` : `${occurrence.name} VWAP`;
      pushLevel(lines, `${occurrence.window_id}-vwap`, occurrence.levels, "vwap", {
        color: VWAP,
        title,
        dashed: basis === "candle_approximation",
      });
    }
  }
  return lines;
}

export function sessionBands(clocks: readonly SessionClock[], fromMs: number, toMs: number): ChartSessionBand[] {
  if (!Number.isFinite(fromMs) || !Number.isFinite(toMs) || toMs < fromMs) return [];
  const bands: ChartSessionBand[] = [];
  const seen = new Set<string>();
  for (const clock of clocks) {
    const style = BAND_STYLE[clock.window_id];
    if (!style || !validClock(clock)) continue;
    for (let cursor = fromMs - 86_400_000 * 2; cursor <= toMs + 86_400_000 * 2; cursor += 86_400_000) {
      const local = localDateParts(clock.timezone, cursor);
      if (!local) continue;
      const startMs = zonedLocalToUtcMs(clock.timezone, local, clock.start_hour, clock.start_minute);
      const endDay = crossesMidnight(clock) ? addDays(local, 1) : local;
      const endMs = zonedLocalToUtcMs(clock.timezone, endDay, clock.end_hour, clock.end_minute);
      if (startMs === null || endMs === null || endMs <= startMs) continue;
      const key = `${clock.window_id}:${startMs}`;
      if (seen.has(key)) continue;
      seen.add(key);
      if (endMs < fromMs || startMs > toMs) continue;
      bands.push({
        id: key,
        name: clock.name,
        startSec: Math.floor(startMs / 1000),
        endSec: Math.floor(endMs / 1000),
        color: style.color,
        labelColor: style.labelColor,
        stroke: style.stroke,
      });
    }
  }
  return bands.sort((left, right) => left.startSec - right.startSec || left.id.localeCompare(right.id));
}

export function sessionRange(
  bars: readonly SessionBar[],
  startSec: number,
  endSec: number,
): { high: number; low: number } | null {
  let high = Number.NEGATIVE_INFINITY;
  let low = Number.POSITIVE_INFINITY;
  let count = 0;
  for (const bar of bars) {
    if (bar.time < startSec || bar.time >= endSec) continue;
    if (!Number.isFinite(bar.high) || !Number.isFinite(bar.low) || bar.high < bar.low) continue;
    high = Math.max(high, bar.high);
    low = Math.min(low, bar.low);
    count += 1;
  }
  if (count === 0) return null;
  return { high, low };
}

export function buildActivityEvents(input: {
  flow: MarketFlow | null;
  sessions: SessionSnapshot | null;
  price: string | null;
  priceSource: string;
  instrumentKey: string;
  nowMs: number;
  memory: CrossingMemory | null;
}): { events: ActivityEvent[]; memory: CrossingMemory } {
  const events: ActivityEvent[] = [];
  const flow = input.flow;
  if (flow) {
    for (const trade of flow.large_trades.trades ?? []) {
      events.push({
        id: `large-${trade.trade_id}`,
        timestampMs: trade.timestamp_ms,
        label: `Grande · ${sideWord(trade.aggressor_side)}`,
        source: "operaciones ejecutadas",
        evidence: [
          `id ${trade.trade_id}`,
          `precio ${trade.price}`,
          `cantidad ${trade.quantity}`,
        ],
        tone: sideTone(trade.aggressor_side),
      });
    }
    for (const event of flow.sweeps.events ?? []) {
      events.push({
        id: `sweep-${event.trade_ids.join("-")}`,
        timestampMs: event.ended_ms,
        label: `Barrido ${event.kind === "confirmed" ? "confirmado" : "potencial"}`,
        source: "barridos",
        evidence: event.evidence.length > 0 ? event.evidence : ["sin evidencia de precios"],
        tone: sideTone(event.side),
      });
    }
    for (const event of flow.absorption.events ?? []) {
      events.push({
        id: `absorb-${event.started_ms ?? "na"}-${event.aggressive_side}`,
        timestampMs: event.ended_ms ?? event.started_ms ?? 0,
        label: `Absorción ${event.kind === "confirmed" ? "confirmada" : "potencial"}`,
        source: "absorción",
        evidence: event.evidence.length > 0 ? event.evidence : ["sin evidencia de libro"],
        tone: sideTone(event.aggressive_side),
      });
    }
  }
  for (const occurrence of input.sessions?.occurrences ?? []) {
    const boundary = occurrence.state === "completed" ? occurrence.end_ms : occurrence.start_ms;
    const label =
      occurrence.state === "completed"
        ? `Cierre ${occurrence.name}`
        : occurrence.state === "upcoming"
          ? `Apertura programada ${occurrence.name}`
          : `Apertura ${occurrence.name}`;
    events.push({
      id: `session-${occurrence.window_id}-${occurrence.state}-${boundary}`,
      timestampMs: boundary,
      label,
      source: "ventana analítica",
      evidence: [
        `zona ${occurrence.timezone}`,
        `inicio ${new Date(occurrence.start_ms).toISOString()}`,
        `fin ${new Date(occurrence.end_ms).toISOString()}`,
      ],
      tone: "text-[#d9d6c8]",
    });
  }
  const watched = observeCrossings(events, input);
  return {
    events: events.sort((left, right) => compareEvents(left, right)),
    memory: watched,
  };
}

type LevelWatch = {
  id: string;
  condition: string;
  crossing: string;
  level: string | null;
  quality: SessionLevels["quality"];
  below: boolean;
  source: string;
};

function observeCrossings(
  events: ActivityEvent[],
  input: {
    sessions: SessionSnapshot | null;
    price: string | null;
    priceSource: string;
    instrumentKey: string;
    nowMs: number;
    memory: CrossingMemory | null;
  },
): CrossingMemory {
  const previous = input.memory?.instrumentKey === input.instrumentKey ? input.memory.tracks : {};
  const next: Record<string, CrossingTrack> = {};
  for (const watch of levelWatches(input.sessions)) {
    if (!DRAWABLE.has(watch.quality) || watch.level === null || input.price === null) continue;
    const level = Number(watch.level);
    const price = Number(input.price);
    if (!Number.isFinite(level) || !Number.isFinite(price) || !Number.isFinite(input.nowMs)) continue;
    const outside = watch.below ? price < level : price > level;
    const prior = previous[watch.id];
    const tone = watch.below ? "text-[#b5524c]" : "text-[#3d9b86]";
    const evidence = [`nivel ${watch.level}`, `precio ${input.price}`, `origen ${input.priceSource}`];
    if (!prior) {
      next[watch.id] = { outside, crossedAtMs: null };
      if (outside) {
        events.push({
          id: `break-${watch.id}`,
          timestampMs: null,
          label: watch.condition,
          source: watch.source,
          evidence: [...evidence, "la hora del cruce no está en los datos"],
          tone,
        });
      }
      continue;
    }
    if (!prior.outside && outside) {
      next[watch.id] = { outside: true, crossedAtMs: input.nowMs };
      events.push({
        id: `break-${watch.id}`,
        timestampMs: input.nowMs,
        label: watch.crossing,
        source: watch.source,
        evidence: [...evidence, "cruce observado en esta lectura"],
        tone,
      });
      continue;
    }
    if (prior.outside && outside) {
      next[watch.id] = { outside: true, crossedAtMs: prior.crossedAtMs };
      events.push({
        id: `break-${watch.id}`,
        timestampMs: prior.crossedAtMs,
        label: prior.crossedAtMs === null ? watch.condition : watch.crossing,
        source: watch.source,
        evidence: [
          ...evidence,
          prior.crossedAtMs === null
            ? "la hora del cruce no está en los datos"
            : "cruce observado en esta lectura",
        ],
        tone,
      });
      continue;
    }
    next[watch.id] = { outside: false, crossedAtMs: null };
  }
  return { instrumentKey: input.instrumentKey, tracks: next };
}

function levelWatches(sessions: SessionSnapshot | null): LevelWatch[] {
  const watches: LevelWatch[] = [];
  for (const occurrence of sessions?.occurrences ?? []) {
    if (occurrence.state === "upcoming") continue;
    const id = `${occurrence.window_id}:${occurrence.start_ms}`;
    watches.push({
      id: `${id}:high`,
      condition: `Precio por encima del máximo de ${occurrence.name}`,
      crossing: `Ruptura del máximo de ${occurrence.name}`,
      level: occurrence.levels.high,
      quality: occurrence.levels.quality,
      below: false,
      source: "rango de sesión",
    });
    watches.push({
      id: `${id}:low`,
      condition: `Precio por debajo del mínimo de ${occurrence.name}`,
      crossing: `Ruptura del mínimo de ${occurrence.name}`,
      level: occurrence.levels.low,
      quality: occurrence.levels.quality,
      below: true,
      source: "rango de sesión",
    });
  }
  const previous = sessions?.previous_day;
  if (previous) {
    watches.push({
      id: `previous:${previous.start_ms}:high`,
      condition: "Precio por encima del máximo UTC",
      crossing: "Ruptura del máximo UTC",
      level: previous.levels.high,
      quality: previous.levels.quality,
      below: false,
      source: "día UTC anterior",
    });
    watches.push({
      id: `previous:${previous.start_ms}:low`,
      condition: "Precio por debajo del mínimo UTC",
      crossing: "Ruptura del mínimo UTC",
      level: previous.levels.low,
      quality: previous.levels.quality,
      below: true,
      source: "día UTC anterior",
    });
  }
  return watches;
}

function compareEvents(left: ActivityEvent, right: ActivityEvent): number {
  if (left.timestampMs === null && right.timestampMs === null) return left.id.localeCompare(right.id);
  if (left.timestampMs === null) return -1;
  if (right.timestampMs === null) return 1;
  return right.timestampMs - left.timestampMs || left.id.localeCompare(right.id);
}

function currentOccurrences(snapshot: SessionSnapshot) {
  const byWindow = new Map<string, (typeof snapshot.occurrences)[number]>();
  for (const occurrence of snapshot.occurrences) {
    const current = byWindow.get(occurrence.window_id);
    if (!current || rank(occurrence.state) < rank(current.state)) {
      byWindow.set(occurrence.window_id, occurrence);
    }
  }
  return [...byWindow.values()];
}

function rank(state: string): number {
  if (state === "active") return 0;
  if (state === "completed") return 1;
  return 2;
}

function pushRange(lines: ChartPriceLine[], snapshot: SessionSnapshot, windowId: string, name: string) {
  const occurrence = currentOccurrences(snapshot).find((item) => item.window_id === windowId);
  if (!occurrence) return;
  const color = RANGE_COLOR[windowId] ?? DAILY;
  pushLevel(lines, `${windowId}-high`, occurrence.levels, "high", { color, title: `${name} máx` });
  pushLevel(lines, `${windowId}-low`, occurrence.levels, "low", { color, title: `${name} mín` });
}

function pushLevel(
  lines: ChartPriceLine[],
  id: string,
  levels: SessionLevels | null | undefined,
  field: "open" | "high" | "low" | "vwap",
  style: { color: string; title: string; dashed?: boolean },
) {
  if (!levels || !DRAWABLE.has(levels.quality)) return;
  const raw = levels[field];
  if (raw === null) return;
  const price = Number(raw);
  if (!Number.isFinite(price)) return;
  lines.push({ id, price, color: style.color, title: style.title, dashed: style.dashed });
}

function sideWord(side: string): string {
  if (side === "buy") return "compra";
  if (side === "sell") return "venta";
  return "sin lado";
}

function sideTone(side: string): string {
  if (side === "buy") return "text-[#3d9b86]";
  if (side === "sell") return "text-[#b5524c]";
  return "text-[#8a8880]";
}

type LocalDate = { year: number; month: number; day: number };

function validClock(clock: SessionClock): boolean {
  return [clock.start_hour, clock.start_minute, clock.end_hour, clock.end_minute].every(
    (value) => Number.isInteger(value) && value >= 0,
  );
}

function crossesMidnight(clock: SessionClock): boolean {
  return (
    clock.end_hour < clock.start_hour ||
    (clock.end_hour === clock.start_hour && clock.end_minute <= clock.start_minute)
  );
}

function addDays(date: LocalDate, days: number): LocalDate {
  const next = new Date(Date.UTC(date.year, date.month - 1, date.day + days));
  return { year: next.getUTCFullYear(), month: next.getUTCMonth() + 1, day: next.getUTCDate() };
}

function localDateParts(timeZone: string, utcMs: number): LocalDate | null {
  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).formatToParts(new Date(utcMs));
    const year = Number(parts.find((part) => part.type === "year")?.value);
    const month = Number(parts.find((part) => part.type === "month")?.value);
    const day = Number(parts.find((part) => part.type === "day")?.value);
    if (!Number.isInteger(year) || !Number.isInteger(month) || !Number.isInteger(day)) return null;
    return { year, month, day };
  } catch {
    return null;
  }
}

function zonedLocalToUtcMs(timeZone: string, date: LocalDate, hour: number, minute: number): number | null {
  const guess = Date.UTC(date.year, date.month - 1, date.day, hour, minute, 0);
  const first = zoneOffsetMs(timeZone, guess);
  if (first === null) return null;
  let utc = guess - first;
  const second = zoneOffsetMs(timeZone, utc);
  if (second === null) return null;
  if (second !== first) utc = guess - second;
  return utc;
}

function zoneOffsetMs(timeZone: string, utcMs: number): number | null {
  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone,
      hourCycle: "h23",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    }).formatToParts(new Date(utcMs));
    const pick = (type: string) => Number(parts.find((part) => part.type === type)?.value);
    const year = pick("year");
    const month = pick("month");
    const day = pick("day");
    const hour = pick("hour");
    const minute = pick("minute");
    const second = pick("second");
    if (![year, month, day, hour, minute, second].every(Number.isFinite)) return null;
    const asUtc = Date.UTC(year, month - 1, day, hour, minute, second);
    return asUtc - utcMs;
  } catch {
    return null;
  }
}
