import type { ReactNode } from "react";
import { displayMetric } from "@/features/market/flow-view";
import { formatPrice } from "@/features/market/format";
import type {
  AbsorptionEvent,
  AggressorSide,
  LargeTrade,
  MarketFlow,
  MetricStatus,
  SweepEvent,
} from "@/types/market";

const HINTS = {
  volume:
    "Base quantity of executed trades in the window. This is not candle volume, not order-book size, and not USD notional.",
  large:
    "Executed trades at least as large as the threshold. The threshold is a percentile of recent base sizes, or an absolute base quantity when one is configured. It is not a hidden cutoff.",
  liquidity:
    "Resting bid and ask size within the shown distance of mid, from a synchronized book only. Best prices are separate from cumulative depth. Imbalance is (bid − ask) / (bid + ask). This is liquidity waiting, not executed pressure.",
  sweeps:
    "Aggressive prints at more than one price. Confirmed when they share a taker order id. Heuristic when the side is known but that id is missing and the prints only cluster in time. A price move by itself is not a sweep.",
  absorption:
    "Aggressive quantity mostly one way while price barely moves. Confirmed when the opposing book is seen absorbing or replenishing. Potential when that book was not observed. This is not a buy or sell signal.",
  delta:
    "Delta is aggressive buy quantity minus aggressive sell quantity in the window. CVD is the running sum since this instrument was selected. Trades with an unknown side are skipped. The percent is how many trades in the window have a known side.",
} as const;

export function MarketFlowPanel({
  flow,
  priceDecimals,
}: {
  flow: MarketFlow | null;
  priceDecimals: number;
}) {
  return (
    <section aria-label="Market flow" className="border-t px-4 py-3 sm:px-6">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-xs tracking-[0.14em] text-muted-foreground uppercase">Market flow</h2>
        <p className="text-xs text-muted-foreground">
          Executed trades, resting book liquidity, and readings derived from them stay separate.
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        <VolumeCard flow={flow} />
        <LargeTradeCard flow={flow} priceDecimals={priceDecimals} />
        <LiquidityCard flow={flow} priceDecimals={priceDecimals} />
        <SweepCard flow={flow} />
        <AbsorptionCard flow={flow} />
        <DeltaCard flow={flow} />
      </div>
    </section>
  );
}

function VolumeCard({ flow }: { flow: MarketFlow | null }) {
  const reading = flow?.volume;
  const status = reading?.status ?? "initializing";
  const windows = reading?.windows ?? [];
  const primary = windows[0];
  const quantity = primary ? displayMetric(primary.base_quantity, primary.status) : null;
  const usd = primary ? displayMetric(primary.usd_amount, primary.status) : null;
  const count = primary && primary.status !== "unavailable" && primary.status !== "initializing" && primary.status !== "invalid"
    ? primary.trade_count
    : null;
  return (
    <Card title="Volume" status={status} hint={HINTS.volume}>
      <p className="text-[11px] text-muted-foreground">Executed base quantity</p>
      <p className="font-mono text-xl tabular-nums">{quantity ?? "—"}</p>
      <p className="text-xs text-muted-foreground">
        {primary ? formatWindow(primary.window_ms) : "—"}
        {count !== null ? ` · ${count} trades` : ""}
      </p>
      {usd !== null ? <p className="text-xs text-muted-foreground">USD amount {usd}</p> : null}
      {windows.slice(1).map((window) => {
        const extra = displayMetric(window.base_quantity, window.status);
        return (
          <p key={window.window_ms} className="text-xs text-muted-foreground">
            {formatWindow(window.window_ms)} {extra ?? "—"}
            {window.status !== status ? (
              <span className="ml-2">
                <StatusText status={window.status} />
              </span>
            ) : null}
          </p>
        );
      })}
      <Sparkline values={status === "live" || status === "stale" ? (reading?.activity ?? []) : []} />
    </Card>
  );
}

function LargeTradeCard({ flow, priceDecimals }: { flow: MarketFlow | null; priceDecimals: number }) {
  const reading = flow?.large_trades;
  const status = reading?.status ?? "initializing";
  const threshold = reading ? displayMetric(reading.threshold, status) : null;
  const trades = status === "live" || status === "stale" ? (reading?.trades ?? []) : [];
  const kind =
    reading?.threshold_kind === "percentile"
      ? "percentile of recent base sizes"
      : reading?.threshold_kind === "absolute"
        ? "absolute base quantity"
        : null;
  return (
    <Card title="Large trades" status={status} hint={HINTS.large}>
      <p className="text-xs text-muted-foreground">
        {threshold !== null && kind ? `Threshold ${threshold} · ${kind}` : "Threshold —"}
      </p>
      {trades.length === 0 ? (
        <p className="text-sm text-muted-foreground">{emptyLabel(status)}</p>
      ) : (
        <ul className="grid gap-1">
          {trades.slice(0, 4).map((trade) => (
            <LargeTradeRow key={trade.trade_id} trade={trade} priceDecimals={priceDecimals} />
          ))}
        </ul>
      )}
    </Card>
  );
}

function LargeTradeRow({ trade, priceDecimals }: { trade: LargeTrade; priceDecimals: number }) {
  return (
    <li className={`grid grid-cols-[3.5rem_1fr_auto] gap-2 font-mono text-xs ${sideClass(trade.aggressor_side)}`}>
      <span>{trade.aggressor_side}</span>
      <span>{formatPrice(trade.price, priceDecimals)}</span>
      <span>
        {trade.quantity} · {formatClock(trade.timestamp_ms)}
      </span>
    </li>
  );
}

function LiquidityCard({ flow, priceDecimals }: { flow: MarketFlow | null; priceDecimals: number }) {
  const reading = flow?.liquidity;
  const status = reading?.status ?? "initializing";
  const bid = reading ? displayMetric(reading.best_bid, status) : null;
  const ask = reading ? displayMetric(reading.best_ask, status) : null;
  const spread = reading ? displayMetric(reading.spread, status) : null;
  return (
    <Card title="Liquidity waiting" status={status} hint={HINTS.liquidity}>
      <p className="text-[11px] text-muted-foreground">Best prices, separate from depth</p>
      <p className="font-mono text-sm tabular-nums">
        Bid {bid ? formatPrice(bid, priceDecimals) : "—"} · Ask {ask ? formatPrice(ask, priceDecimals) : "—"}
      </p>
      <p className="text-xs text-muted-foreground">
        Spread {spread ? formatPrice(spread, priceDecimals) : "—"}
      </p>
      {status === "live" || status === "stale"
        ? (reading?.ranges ?? []).map((range) => (
            <p key={range.range} className="text-xs text-muted-foreground">
              {formatRange(range.range)} · bid depth {range.bid_depth ?? "—"} · ask depth{" "}
              {range.ask_depth ?? "—"} · imbalance {range.imbalance ?? "—"}
            </p>
          ))
        : null}
    </Card>
  );
}

function SweepCard({ flow }: { flow: MarketFlow | null }) {
  const reading = flow?.sweeps;
  const status = reading?.status ?? "initializing";
  const events = status === "live" || status === "stale" ? (reading?.events ?? []) : [];
  return (
    <Card title="Sweeps" status={status} hint={HINTS.sweeps}>
      <p className="text-xs text-muted-foreground">
        {reading ? `Window ${formatWindow(reading.window_ms)}` : "Window —"}
      </p>
      {events.length === 0 ? (
        <p className="text-sm text-muted-foreground">{emptyLabel(status)}</p>
      ) : (
        <ul className="grid gap-1">
          {events.slice(0, 3).map((event) => (
            <SweepRow key={event.trade_ids.join("-")} event={event} />
          ))}
        </ul>
      )}
    </Card>
  );
}

function SweepRow({ event }: { event: SweepEvent }) {
  return (
    <li className={`text-xs ${sideClass(event.side)}`}>
      <span className="uppercase">{event.kind}</span> {event.side} · {event.quantity} across{" "}
      {event.prices.length} prices
    </li>
  );
}

function AbsorptionCard({ flow }: { flow: MarketFlow | null }) {
  const reading = flow?.absorption;
  const status = reading?.status ?? "initializing";
  const events = status === "live" || status === "stale" ? (reading?.events ?? []) : [];
  return (
    <Card title="Absorption" status={status} hint={HINTS.absorption}>
      <p className="text-xs text-muted-foreground">
        {reading ? `Window ${formatWindow(reading.window_ms)}` : "Window —"}
      </p>
      {events.length === 0 ? (
        <p className="text-sm text-muted-foreground">{emptyLabel(status)}</p>
      ) : (
        events.slice(0, 2).map((event) => <AbsorptionRow key={event.kind + event.aggressive_side} event={event} />)
      )}
    </Card>
  );
}

function AbsorptionRow({ event }: { event: AbsorptionEvent }) {
  return (
    <div className={`text-xs ${sideClass(event.aggressive_side)}`}>
      <p>
        <span className="uppercase">{event.kind}</span> aggressive {event.aggressive_side}{" "}
        {event.aggressive_quantity}
      </p>
      <p className="text-muted-foreground">{event.evidence[0]}</p>
    </div>
  );
}

function DeltaCard({ flow }: { flow: MarketFlow | null }) {
  const reading = flow?.delta;
  const status = reading?.status ?? "initializing";
  const cvdStatus = reading?.cvd_status ?? "initializing";
  const delta = reading ? displayMetric(reading.delta, status) : null;
  const cvd = reading ? displayMetric(reading.cvd, cvdStatus) : null;
  const points =
    cvdStatus === "live" || cvdStatus === "stale"
      ? (reading?.cvd_points ?? []).map((point) => point.cvd)
      : [];
  return (
    <Card title="Delta / CVD" status={status} hint={HINTS.delta}>
      <p className="text-[11px] text-muted-foreground">
        Aggressive base quantity{reading ? ` · ${formatWindow(reading.window_ms)}` : ""}
      </p>
      <p className={`font-mono text-xl tabular-nums ${signedClass(delta)}`}>{delta ?? "—"}</p>
      <p className="text-xs text-muted-foreground">
        CVD <span className={signedClass(cvd)}>{cvd ?? "—"}</span>
        {cvdStatus !== status ? <StatusText status={cvdStatus} /> : null}
      </p>
      <p className="text-xs text-muted-foreground">
        {reading?.known_side_percent !== null && reading?.known_side_percent !== undefined
          ? `${formatCoverage(reading.known_side_percent)} have a known side`
          : "Known side —"}
      </p>
      <Sparkline values={points} positive={delta !== null && !delta.startsWith("-") && delta !== "0"} />
    </Card>
  );
}

function Card({
  title,
  status,
  hint,
  children,
}: {
  title: string;
  status: MetricStatus;
  hint: string;
  children: ReactNode;
}) {
  return (
    <article aria-label={title} data-status={status} className="rounded-lg border bg-card/40 p-3">
      <div className="mb-2 flex items-center justify-between gap-2">
        <h3 className="text-sm font-medium">
          {title}
          <button
            type="button"
            className="ml-1 text-xs text-muted-foreground"
            title={hint}
            aria-label={hint}
          >
            ?
          </button>
        </h3>
        <StatusText status={status} />
      </div>
      <div className="grid gap-1">{children}</div>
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
          ? "text-[#d4655b]"
          : "text-muted-foreground";
  return <span className={`text-[11px] tracking-wide uppercase ${tone}`}>{status}</span>;
}

function Sparkline({ values, positive = false }: { values: string[]; positive?: boolean }) {
  const numbers = values.map(Number).filter((value) => Number.isFinite(value));
  if (numbers.length < 2) return null;
  const min = Math.min(...numbers);
  const max = Math.max(...numbers);
  const span = max - min || 1;
  const step = 100 / (numbers.length - 1);
  const points = numbers
    .map((value, index) => {
      const x = index * step;
      const y = 20 - ((value - min) / span) * 18;
      return `${x.toFixed(2)},${y.toFixed(2)}`;
    })
    .join(" ");
  const stroke = positive ? "#2fad90" : "currentColor";
  return (
    <svg viewBox="0 0 100 22" className="mt-1 h-6 w-full text-muted-foreground" aria-hidden="true">
      <polyline fill="none" stroke={stroke} strokeWidth="1.5" points={points} />
    </svg>
  );
}

function emptyLabel(status: MetricStatus): string {
  if (status === "live") return "None in this window";
  if (status === "stale") return "No reading in the retained window";
  return "—";
}

function sideClass(side: AggressorSide | "buy" | "sell"): string {
  if (side === "buy") return "text-[#2fad90]";
  if (side === "sell") return "text-[#d4655b]";
  return "text-foreground";
}

function signedClass(value: string | null): string {
  if (value === null) return "text-foreground";
  const amount = Number(value);
  if (!Number.isFinite(amount) || amount === 0) return "text-foreground";
  return amount > 0 ? "text-[#2fad90]" : "text-[#d4655b]";
}

function formatWindow(ms: number): string {
  if (ms % 60_000 === 0) return `${ms / 60_000}m window`;
  if (ms % 1_000 === 0) return `${ms / 1_000}s window`;
  return `${ms} ms window`;
}

function formatRange(value: string): string {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return value;
  return `${(amount * 100).toFixed(2)}% around mid`;
}

function formatCoverage(value: string): string {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return value;
  return `${Math.round(amount * 100)}%`;
}

function formatClock(timestampMs: number): string {
  const date = new Date(timestampMs);
  if (Number.isNaN(date.getTime())) return "—";
  return `${date.toISOString().slice(11, 19)} UTC`;
}
