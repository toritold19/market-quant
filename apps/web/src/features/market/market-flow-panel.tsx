import { createContext, useContext, type ReactNode } from "react";
import { displayMetric } from "@/features/market/flow-view";
import { formatPrice } from "@/features/market/format";
import type {
  AbsorptionEvent,
  AggressorSide,
  DepthRange,
  LargeTrade,
  MarketFlow,
  MetricStatus,
  SweepEvent,
} from "@/types/market";

const BUY = "#3d9b86";
const SELL = "#b5524c";

const HINTS = {
  volume:
    "Cantidad base de operaciones ejecutadas en la ventana. No es el volumen de la vela, ni el tamaño del libro, ni el nocional en USD.",
  large:
    "Operaciones ejecutadas al menos tan grandes como el umbral. El umbral es un percentil de los tamaños recientes, o una cantidad base absoluta si está configurada.",
  liquidity:
    "Tamaño en reposo de la compra y la venta dentro de la distancia al medio, solo con el libro sincronizado. Los mejores precios van aparte de la profundidad acumulada. El desequilibrio es (bid − ask) / (bid + ask). Es liquidez esperando, no presión ejecutada.",
  sweeps:
    "Impresiones agresivas en más de un precio. Confirmado si comparten id de orden tomadora. Heurístico si el lado se conoce pero falta ese id y solo se agrupan en el tiempo. Un movimiento de precio solo no es un barrido.",
  absorption:
    "Cantidad agresiva mayormente de un lado con poco avance de precio. Confirmada si el libro opuesto se ve absorbiendo o reponiendo. Potencial si ese libro no se observó. No es una señal de compra o venta.",
  delta:
    "El delta es cantidad agresiva de compra menos cantidad agresiva de venta en la ventana. El CVD es la suma desde que se eligió este instrumento. Las operaciones sin lado se omiten. El porcentaje es cuántas operaciones de la ventana tienen lado conocido.",
} as const;

const STATUS_LABEL: Record<MetricStatus, string> = {
  live: "en vivo",
  stale: "desactualizado",
  unavailable: "no disponible",
  initializing: "iniciando",
  invalid: "inválido",
};

const ExpandedFlow = createContext(false);

export function MarketFlowPanel({
  flow,
  priceDecimals,
  expanded = false,
}: {
  flow: MarketFlow | null;
  priceDecimals: number;
  expanded?: boolean;
}) {
  return (
    <ExpandedFlow.Provider value={expanded}>
    <section aria-label="Flujo del mercado" className={expanded ? "px-3 py-3" : "border-b border-white/10 px-3 py-1"}>
      <h2 className={expanded ? "mb-3 text-sm font-medium tracking-wide uppercase" : "mb-1 text-[11px] font-medium tracking-wide uppercase"}>
        Flujo del mercado
      </h2>
      <div className={expanded ? "grid gap-3 md:grid-cols-2 xl:grid-cols-3" : "grid gap-1 sm:grid-cols-2 lg:grid-cols-6"}>
        <VolumeCard flow={flow} />
        <LargeTradeCard flow={flow} priceDecimals={priceDecimals} />
        <LiquidityCard flow={flow} priceDecimals={priceDecimals} />
        <SweepCard flow={flow} />
        <AbsorptionCard flow={flow} />
        <DeltaCard flow={flow} />
      </div>
    </section>
    </ExpandedFlow.Provider>
  );
}

function VolumeCard({ flow }: { flow: MarketFlow | null }) {
  const reading = flow?.volume;
  const status = reading?.status ?? "initializing";
  const windows = reading?.windows ?? [];
  const primary = windows[0];
  const shown = showsNumbers(status);
  const quantity = primary ? displayMetric(primary.base_quantity, primary.status) : null;
  const usd = primary ? displayMetric(primary.usd_amount, primary.status) : null;
  const count =
    primary && showsNumbers(primary.status) && primary.trade_count !== null
      ? primary.trade_count
      : null;
  const activity = shown ? (reading?.activity ?? []) : [];
  return (
    <Card
      title="Volumen"
      status={status}
      hint={HINTS.volume}
      windowLabel={primary ? formatPeriod(primary.window_ms) : "periodo —"}
      value={quantity}
      detail={
        count !== null
          ? `${count} ${count === 1 ? "operación" : "operaciones"} · cantidad base`
          : "cantidad base ejecutada"
      }
      chart={<ActivityChart values={activity} />}
    >
      {usd !== null ? <p className="text-xs text-muted-foreground">USD {usd}</p> : null}
    </Card>
  );
}

function LargeTradeCard({ flow, priceDecimals }: { flow: MarketFlow | null; priceDecimals: number }) {
  const reading = flow?.large_trades;
  const status = reading?.status ?? "initializing";
  const shown = showsNumbers(status);
  const threshold = reading ? displayMetric(reading.threshold, status) : null;
  const trades = shown ? (reading?.trades ?? []) : [];
  const latest = trades[0];
  const kind =
    reading?.threshold_kind === "percentile"
      ? "percentil"
      : reading?.threshold_kind === "absolute"
        ? "absoluto"
        : null;
  return (
    <Card
      title="Grandes operaciones"
      status={status}
      hint={HINTS.large}
      windowLabel={largeWindowLabel(reading?.window_ms, threshold, kind)}
      value={latest ? latest.quantity : null}
      valueClass={latest ? sideClass(latest.aggressor_side) : undefined}
      detail={latest ? latestDetail(latest, priceDecimals) : emptyLabel(status)}
      chart={
        <Bars
          label="Tamaño de las operaciones grandes"
          bars={[...trades].reverse().map((trade) => ({
            value: Number(trade.quantity),
            side: barSide(trade.aggressor_side),
          }))}
        />
      }
    />
  );
}

function LiquidityCard({ flow, priceDecimals }: { flow: MarketFlow | null; priceDecimals: number }) {
  const reading = flow?.liquidity;
  const status = reading?.status ?? "initializing";
  const shown = showsNumbers(status);
  const ranges = shown ? (reading?.ranges ?? []) : [];
  const tight = ranges[0];
  const imbalance = tight ? displayMetric(tight.imbalance, status) : null;
  const bid = reading ? displayMetric(reading.best_bid, status) : null;
  const ask = reading ? displayMetric(reading.best_ask, status) : null;
  const spread = reading ? displayMetric(reading.spread, status) : null;
  const bidDepth = tight ? displayMetric(tight.bid_depth, status) : null;
  const askDepth = tight ? displayMetric(tight.ask_depth, status) : null;
  return (
    <Card
      title="Liquidez esperando"
      status={status}
      hint={HINTS.liquidity}
      windowLabel={reading?.window_ms !== undefined ? formatPeriod(reading.window_ms) : "periodo —"}
      value={imbalance === null ? null : formatRatio(imbalance)}
      valueClass={signedClass(imbalance)}
      detail={imbalancePhrase(imbalance)}
      chart={<DepthChart ranges={ranges} />}
    >
      <p className="text-xs text-muted-foreground">
        Compra {bid ? formatPrice(bid, priceDecimals) : "—"} · Venta{" "}
        {ask ? formatPrice(ask, priceDecimals) : "—"}
      </p>
      <p className="text-xs text-muted-foreground">
        Diferencia {spread ? formatPrice(spread, priceDecimals) : "—"}
        {tight ? ` · ${formatRange(tight.range)} del medio` : ""}
        {bidDepth !== null || askDepth !== null
          ? ` · profundidad compra ${bidDepth ?? "—"} · venta ${askDepth ?? "—"}`
          : ""}
      </p>
    </Card>
  );
}

function SweepCard({ flow }: { flow: MarketFlow | null }) {
  const reading = flow?.sweeps;
  const status = reading?.status ?? "initializing";
  const shown = showsNumbers(status);
  const events = shown ? (reading?.events ?? []) : [];
  const latest = events[0];
  return (
    <Card
      title="Barridos"
      status={status}
      hint={HINTS.sweeps}
      windowLabel={reading ? formatPeriod(reading.window_ms) : "periodo —"}
      value={latest ? latest.quantity : null}
      valueClass={latest ? sideClass(latest.side) : undefined}
      detail={latest ? sweepDetail(latest) : emptyLabel(status)}
      chart={
        <Bars
          label="Cantidad de cada barrido"
          bars={[...events].reverse().map((event) => ({
            value: Number(event.quantity),
            side: event.side,
          }))}
        />
      }
    />
  );
}

function AbsorptionCard({ flow }: { flow: MarketFlow | null }) {
  const reading = flow?.absorption;
  const status = reading?.status ?? "initializing";
  const shown = showsNumbers(status);
  const events = shown ? (reading?.events ?? []) : [];
  const latest = events[0];
  return (
    <Card
      title="Absorción"
      status={status}
      hint={HINTS.absorption}
      windowLabel={reading ? formatPeriod(reading.window_ms) : "periodo —"}
      value={latest ? latest.aggressive_quantity : null}
      valueClass={latest ? sideClass(latest.aggressive_side) : undefined}
      detail={latest ? absorptionDetail(latest) : emptyLabel(status)}
      chart={
        latest ? (
          <Bars
            label="Cantidad agresiva y la del otro lado"
            bars={[
              { value: Number(latest.aggressive_quantity), side: latest.aggressive_side },
              {
                value: Number(latest.other_quantity),
                side: latest.aggressive_side === "buy" ? "sell" : "buy",
              },
            ]}
          />
        ) : null
      }
    />
  );
}

function DeltaCard({ flow }: { flow: MarketFlow | null }) {
  const reading = flow?.delta;
  const status = reading?.status ?? "initializing";
  const cvdStatus = reading?.cvd_status ?? "initializing";
  const delta = reading ? displayMetric(reading.delta, status) : null;
  const cvd = reading ? displayMetric(reading.cvd, cvdStatus) : null;
  const points =
    showsNumbers(cvdStatus) ? (reading?.cvd_points ?? []).map((point) => point.cvd) : [];
  const coverage =
    showsNumbers(status) &&
    reading?.known_side_percent !== null &&
    reading?.known_side_percent !== undefined
      ? reading.known_side_percent
      : null;
  return (
    <Card
      title="Delta / CVD"
      status={status}
      hint={HINTS.delta}
      windowLabel={reading ? formatPeriod(reading.window_ms) : "periodo —"}
      value={delta}
      valueClass={signedClass(delta)}
      detail={deltaPhrase(delta)}
      chart={<CvdChart values={points} />}
    >
      <p className="text-xs text-muted-foreground">
        CVD <span className={signedClass(cvd)}>{cvd ?? "—"}</span>
        {cvdStatus !== status ? (
          <span className="ml-2">
            <StatusText status={cvdStatus} />
          </span>
        ) : null}
      </p>
      <p className="text-xs text-muted-foreground">
        {coverage !== null ? `${formatCoverage(coverage)} con lado conocido` : "lado conocido —"}
      </p>
    </Card>
  );
}

function Card({
  title,
  status,
  hint,
  windowLabel,
  value,
  valueClass,
  detail,
  chart,
  children,
}: {
  title: string;
  status: MetricStatus;
  hint: string;
  windowLabel: string;
  value: string | null;
  valueClass?: string;
  detail: string;
  chart: ReactNode;
  children?: ReactNode;
}) {
  const expanded = useContext(ExpandedFlow);
  return (
    <article
      aria-label={title}
      data-status={status}
      title={hint}
      className={expanded ? "min-w-0 border border-white/10 bg-[#0c0d0d] px-3 py-3" : "min-w-0 border border-white/10 bg-[#0c0d0d] px-2 py-1.5"}
    >
      <div className="mb-2 flex items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-medium">
            {title}
            <button type="button" className="ml-1 text-xs text-muted-foreground" title={hint} aria-label={hint}>
              ?
            </button>
          </h3>
          <p className="text-[11px] text-muted-foreground">{windowLabel}</p>
        </div>
        <StatusText status={status} />
      </div>
      <p className={`font-mono leading-none tabular-nums ${expanded ? "text-2xl" : "text-sm"} ${valueClass ?? ""}`}>{value ?? "—"}</p>
      <p className={`mt-1 text-[11px] leading-snug ${valueClass ?? "text-muted-foreground"}`}>{detail}</p>
      {chart ? <div className="mt-1">{chart}</div> : null}
      {children ? <div className="mt-2 grid gap-1">{children}</div> : null}
    </article>
  );
}

function StatusText({ status }: { status: MetricStatus }) {
  const tone =
    status === "live"
      ? "text-primary"
      : status === "stale"
        ? "text-[#d4a35b]"
        : status === "invalid"
          ? "text-[#b5524c]"
          : "text-muted-foreground";
  return <span className={`text-[11px] tracking-wide uppercase ${tone}`}>{STATUS_LABEL[status]}</span>;
}

function ActivityChart({ values }: { values: string[] }) {
  const numbers = finiteNumbers(values);
  if (!numbers || numbers.length < 2) return null;
  const path = linePoints(numbers);
  const area = `0,36 ${path} 100,36`;
  return (
    <svg viewBox="0 0 100 36" className="h-8 w-full text-foreground" role="img" aria-label="Cantidad base por tramo">
      <polygon points={area} fill="currentColor" opacity="0.12" />
      <polyline fill="none" stroke="currentColor" strokeWidth="1.6" points={path} />
    </svg>
  );
}

function CvdChart({ values }: { values: string[] }) {
  const numbers = finiteNumbers(values);
  if (!numbers || numbers.length < 2) return null;
  const coords = coordinates(numbers);
  return (
    <svg viewBox="0 0 100 36" className="h-8 w-full" role="img" aria-label="CVD de la sesión">
      {coords.slice(1).map((point, index) => {
        const previous = coords[index];
        if (!previous) return null;
        const rising = point.value > previous.value;
        const falling = point.value < previous.value;
        const stroke = rising ? BUY : falling ? SELL : "currentColor";
        return (
          <line
            key={`${point.x}-${index}`}
            x1={previous.x}
            y1={previous.y}
            x2={point.x}
            y2={point.y}
            stroke={stroke}
            strokeWidth="1.6"
          />
        );
      })}
    </svg>
  );
}

function Bars({
  bars,
  label,
}: {
  bars: { value: number; side: "buy" | "sell" | "neutral" }[];
  label: string;
}) {
  const drawn = bars.filter((bar) => Number.isFinite(bar.value) && bar.value >= 0);
  if (drawn.length === 0) return null;
  const max = Math.max(...drawn.map((bar) => bar.value));
  if (max <= 0) return null;
  const width = 100 / drawn.length;
  return (
    <svg viewBox="0 0 100 36" className="h-8 w-full" role="img" aria-label={label}>
      {drawn.map((bar, index) => {
        const height = (bar.value / max) * 30;
        const x = index * width + width * 0.18;
        return (
          <rect
            key={`${bar.side}-${index}`}
            x={x}
            y={34 - height}
            width={width * 0.64}
            height={height}
            rx="1"
            fill={bar.side === "buy" ? BUY : bar.side === "sell" ? SELL : "currentColor"}
          />
        );
      })}
    </svg>
  );
}

function DepthChart({ ranges }: { ranges: DepthRange[] }) {
  const rows = ranges.flatMap((range) => {
    const bid = range.bid_depth === null ? null : Number(range.bid_depth);
    const ask = range.ask_depth === null ? null : Number(range.ask_depth);
    if ((bid === null || !Number.isFinite(bid)) && (ask === null || !Number.isFinite(ask))) return [];
    return [{ bid: bid !== null && Number.isFinite(bid) ? bid : null, ask: ask !== null && Number.isFinite(ask) ? ask : null }];
  });
  const max = Math.max(0, ...rows.flatMap((row) => [row.bid ?? 0, row.ask ?? 0]));
  if (rows.length === 0 || max <= 0) return null;
  const band = 100 / rows.length;
  return (
    <svg viewBox="0 0 100 36" className="h-8 w-full" role="img" aria-label="Profundidad de compra y de venta">
      {rows.map((row, index) => {
        const bidHeight = row.bid === null ? 0 : (row.bid / max) * 30;
        const askHeight = row.ask === null ? 0 : (row.ask / max) * 30;
        const x = index * band;
        return (
          <g key={index}>
            {bidHeight > 0 ? (
              <rect x={x + 2} y={34 - bidHeight} width={band / 2 - 3} height={bidHeight} rx="1" fill={BUY} />
            ) : null}
            {askHeight > 0 ? (
              <rect x={x + band / 2 + 1} y={34 - askHeight} width={band / 2 - 3} height={askHeight} rx="1" fill={SELL} />
            ) : null}
          </g>
        );
      })}
    </svg>
  );
}

function finiteNumbers(values: string[]): number[] | null {
  if (values.length === 0) return null;
  const numbers = values.map(Number);
  if (numbers.some((value) => !Number.isFinite(value))) return null;
  return numbers;
}

function coordinates(numbers: number[]): { x: number; y: number; value: number }[] {
  const min = Math.min(...numbers);
  const max = Math.max(...numbers);
  const span = max - min || 1;
  const step = numbers.length === 1 ? 0 : 100 / (numbers.length - 1);
  return numbers.map((value, index) => ({
    x: index * step,
    y: 32 - ((value - min) / span) * 28,
    value,
  }));
}

function linePoints(numbers: number[]): string {
  return coordinates(numbers)
    .map((point) => `${point.x.toFixed(2)},${point.y.toFixed(2)}`)
    .join(" ");
}

function showsNumbers(status: MetricStatus): boolean {
  return status === "live" || status === "stale";
}

function emptyLabel(status: MetricStatus): string {
  if (status === "live") return "ninguno en esta ventana";
  if (status === "stale") return "sin lectura en la ventana retenida";
  return "—";
}

function sideWord(side: AggressorSide | "buy" | "sell"): string {
  if (side === "buy") return "compra";
  if (side === "sell") return "venta";
  return "lado desconocido";
}

function barSide(side: AggressorSide): "buy" | "sell" | "neutral" {
  if (side === "buy" || side === "sell") return side;
  return "neutral";
}

function sideClass(side: AggressorSide | "buy" | "sell"): string {
  if (side === "buy") return "text-[#3d9b86]";
  if (side === "sell") return "text-[#b5524c]";
  return "text-foreground";
}

function signedClass(value: string | null): string {
  if (value === null) return "text-foreground";
  const amount = Number(value);
  if (!Number.isFinite(amount) || amount === 0) return "text-foreground";
  return amount > 0 ? "text-[#3d9b86]" : "text-[#b5524c]";
}

function latestDetail(trade: LargeTrade, priceDecimals: number): string {
  return `${sideWord(trade.aggressor_side)} · ${formatPrice(trade.price, priceDecimals)} · ${formatClock(trade.timestamp_ms)}`;
}

function sweepDetail(event: SweepEvent): string {
  const kind = event.kind === "confirmed" ? "confirmado" : "potencial";
  return `${kind} · ${sideWord(event.side)} · ${event.prices.length} precios`;
}

function absorptionDetail(event: AbsorptionEvent): string {
  const kind = event.kind === "confirmed" ? "confirmada" : "potencial";
  return `${kind} · ${sideWord(event.aggressive_side)} · no es una señal`;
}

function formatRatio(value: string): string {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return value;
  return amount.toFixed(4).replace(/\.?0+$/, "");
}

function imbalancePhrase(value: string | null): string {
  if (value === null) return "desequilibrio —";
  const amount = Number(value);
  if (!Number.isFinite(amount)) return "desequilibrio —";
  if (amount > 0) return "más liquidez compradora";
  if (amount < 0) return "más liquidez vendedora";
  return "equilibrada";
}

function deltaPhrase(value: string | null): string {
  if (value === null) return "delta —";
  const amount = Number(value);
  if (!Number.isFinite(amount)) return "delta —";
  if (amount > 0) return "mandan las compras";
  if (amount < 0) return "mandan las ventas";
  return "sin diferencia";
}

function largeWindowLabel(
  windowMs: number | undefined,
  threshold: string | null,
  kind: string | null,
): string {
  const period = windowMs === undefined ? "periodo —" : formatPeriod(windowMs);
  if (threshold !== null && kind) return `${period} · umbral ${threshold} · ${kind}`;
  return period;
}

function formatPeriod(ms: number): string {
  const named: Record<number, string> = {
    60_000: "1m",
    300_000: "5m",
    900_000: "15m",
    1_800_000: "30m",
    3_600_000: "1h",
    14_400_000: "4h",
    43_200_000: "12h",
    86_400_000: "1d",
  };
  return named[ms] ?? formatWindow(ms);
}

function formatWindow(ms: number): string {
  if (ms % 3_600_000 === 0) {
    const hours = ms / 3_600_000;
    return hours === 1 ? "1 hora" : `${hours} horas`;
  }
  if (ms % 60_000 === 0) {
    const minutes = ms / 60_000;
    return minutes === 1 ? "1 min" : `${minutes} min`;
  }
  if (ms % 1_000 === 0) {
    const seconds = ms / 1_000;
    return seconds === 1 ? "1 s" : `${seconds} s`;
  }
  return `${ms} ms`;
}

function formatRange(value: string): string {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return value;
  return `${(amount * 100).toFixed(2)} %`;
}

function formatCoverage(value: string): string {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return value;
  return `${Math.round(amount * 100)} %`;
}

function formatClock(timestampMs: number): string {
  const date = new Date(timestampMs);
  if (Number.isNaN(date.getTime())) return "—";
  return `${date.toISOString().slice(11, 19)} UTC`;
}
