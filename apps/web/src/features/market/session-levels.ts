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
  timestampMs: number;
  label: string;
  source: string;
  evidence: string[];
  tone: string;
};

export const OVERLAY_TOGGLES: { id: OverlayId; label: string }[] = [
  { id: "asia-range", label: "Asia" },
  { id: "london-range", label: "Londres" },
  { id: "newyork-range", label: "Nueva York" },
  { id: "opens", label: "Aperturas" },
  { id: "daily-open", label: "Apertura diaria" },
  { id: "previous-day", label: "Ayer" },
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
      title: "Apertura diaria",
    });
  }
  if (wanted.has("previous-day") && snapshot.previous_day?.levels.quality === "complete") {
    pushLevel(lines, "pdh", snapshot.previous_day.levels, "high", {
      color: PREVIOUS,
      title: "Máx. ayer",
      dashed: true,
    });
    pushLevel(lines, "pdl", snapshot.previous_day.levels, "low", {
      color: PREVIOUS,
      title: "Mín. ayer",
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

export function buildActivityEvents(input: {
  flow: MarketFlow | null;
  sessions: SessionSnapshot | null;
  price: string | null;
  priceSource: string;
}): ActivityEvent[] {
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
    if (occurrence.state === "upcoming") continue;
    pushBreakout(events, {
      id: `${occurrence.window_id}-high`,
      timestampMs: boundary,
      label: `Ruptura del máximo de ${occurrence.name}`,
      level: occurrence.levels.high,
      quality: occurrence.levels.quality,
      price: input.price,
      priceSource: input.priceSource,
      source: "rango de sesión",
    });
    pushBreakout(events, {
      id: `${occurrence.window_id}-low`,
      timestampMs: boundary,
      label: `Ruptura del mínimo de ${occurrence.name}`,
      level: occurrence.levels.low,
      quality: occurrence.levels.quality,
      price: input.price,
      priceSource: input.priceSource,
      source: "rango de sesión",
      below: true,
    });
  }
  const previous = input.sessions?.previous_day;
  if (previous?.levels.quality === "complete") {
    pushBreakout(events, {
      id: "previous-high",
      timestampMs: previous.end_ms,
      label: "Ruptura del máximo de ayer",
      level: previous.levels.high,
      quality: previous.levels.quality,
      price: input.price,
      priceSource: input.priceSource,
      source: "día UTC anterior",
    });
    pushBreakout(events, {
      id: "previous-low",
      timestampMs: previous.end_ms,
      label: "Ruptura del mínimo de ayer",
      level: previous.levels.low,
      quality: previous.levels.quality,
      price: input.price,
      priceSource: input.priceSource,
      source: "día UTC anterior",
      below: true,
    });
  }
  return events.sort((left, right) => right.timestampMs - left.timestampMs);
}

function pushBreakout(
  events: ActivityEvent[],
  input: {
    id: string;
    timestampMs: number;
    label: string;
    level: string | null;
    quality: SessionLevels["quality"];
    price: string | null;
    priceSource: string;
    source: string;
    below?: boolean;
  },
) {
  if (!DRAWABLE.has(input.quality) || input.level === null || input.price === null) return;
  const level = Number(input.level);
  const price = Number(input.price);
  if (!Number.isFinite(level) || !Number.isFinite(price)) return;
  const crossed = input.below ? price < level : price > level;
  if (!crossed) return;
  events.push({
    id: `break-${input.id}`,
    timestampMs: input.timestampMs,
    label: input.label,
    source: input.source,
    evidence: [`nivel ${input.level}`, `precio ${input.price}`, `origen ${input.priceSource}`],
    tone: input.below ? "text-[#b5524c]" : "text-[#3d9b86]",
  });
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
