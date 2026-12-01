import { liveOrderBook } from "@/features/market/order-book-view";
import { formatPrice } from "@/features/market/format";
import type { MarketFlow, OrderBookState } from "@/types/market";

const VISIBLE = 8;

export function TerminalRail({
  book,
  flow,
  priceDecimals,
  sizeDecimals,
}: {
  book: OrderBookState | null;
  flow: MarketFlow | null;
  priceDecimals: number;
  sizeDecimals: number;
}) {
  return (
    <div className="grid min-w-0 gap-2 p-2">
      <BookPane book={book} priceDecimals={priceDecimals} sizeDecimals={sizeDecimals} />
      <TradePane flow={flow} priceDecimals={priceDecimals} sizeDecimals={sizeDecimals} />
    </div>
  );
}

export function ActivityTimeline({
  flow,
  priceDecimals,
  sizeDecimals,
}: {
  flow: MarketFlow | null;
  priceDecimals: number;
  sizeDecimals: number;
}) {
  const rows = timelineRows(flow, priceDecimals, sizeDecimals);
  return (
    <details className="border-t border-white/10">
      <summary className="cursor-pointer px-3 py-1.5 text-[11px] tracking-wide text-[#8a8880] uppercase">
        Actividad {rows.length > 0 ? `· ${rows.length}` : ""}
      </summary>
      {rows.length === 0 ? (
        <p className="px-3 pb-2 text-xs text-[#8a8880]">Sin eventos con datos de origen.</p>
      ) : (
        <ol className="max-h-40 overflow-auto px-3 pb-2">
          {rows.map((row) => (
            <li key={row.key} className="grid grid-cols-[4.5rem_minmax(0,1fr)] gap-2 border-t border-white/5 py-1 text-[11px]">
              <span className="font-mono text-[#8a8880]">{row.time}</span>
              <span className="min-w-0">
                <span className={row.tone}>{row.label}</span>
                <span className="text-[#b7b6b0]"> · {row.detail}</span>
              </span>
            </li>
          ))}
        </ol>
      )}
    </details>
  );
}

function BookPane({
  book,
  priceDecimals,
  sizeDecimals,
}: {
  book: OrderBookState | null;
  priceDecimals: number;
  sizeDecimals: number;
}) {
  const live = liveOrderBook(book);
  const status = bookStatus(book);
  const bids = live?.bids.slice(0, VISIBLE) ?? [];
  const asks = live?.asks.slice(0, VISIBLE) ?? [];
  const maxSize = Math.max(
    0,
    ...bids.map((level) => Number(level.size)),
    ...asks.map((level) => Number(level.size)),
  );
  return (
    <section aria-label="Libro de órdenes" className="min-w-0 border border-white/10">
      <header className="flex items-center justify-between px-2 py-1 text-[11px] uppercase">
        <span>Libro</span>
        <span className="text-[#8a8880]">{status}</span>
      </header>
      {live ? (
        <div className="grid grid-cols-2 gap-2 px-2 pb-2 font-mono text-[11px]">
          <LevelColumn
            title="Compra"
            levels={bids}
            maxSize={maxSize}
            priceDecimals={priceDecimals}
            sizeDecimals={sizeDecimals}
            tone="text-[#3d9b86]"
            bar="bg-[#3d9b86]/30"
          />
          <LevelColumn
            title="Venta"
            levels={asks}
            maxSize={maxSize}
            priceDecimals={priceDecimals}
            sizeDecimals={sizeDecimals}
            tone="text-[#b5524c]"
            bar="bg-[#b5524c]/30"
          />
          <p className="col-span-2 text-[#8a8880]">
            Medio {live.mid_price ? formatPrice(live.mid_price, priceDecimals) : "—"} · Diferencia{" "}
            {live.spread ? formatPrice(live.spread, priceDecimals) : "—"}
          </p>
        </div>
      ) : (
        <p className="px-2 pb-2 text-xs text-[#8a8880]">El libro no está confirmado.</p>
      )}
    </section>
  );
}

function LevelColumn({
  title,
  levels,
  maxSize,
  priceDecimals,
  sizeDecimals,
  tone,
  bar,
}: {
  title: string;
  levels: { price: string; size: string; cumulative: string }[];
  maxSize: number;
  priceDecimals: number;
  sizeDecimals: number;
  tone: string;
  bar: string;
}) {
  return (
    <div>
      <p className={`mb-1 ${tone}`}>{title}</p>
      <p className="grid grid-cols-3 gap-1 text-[#8a8880]">
        <span>Precio</span>
        <span>Tam.</span>
        <span>Acum.</span>
      </p>
      {levels.map((level) => {
        const width = maxSize > 0 ? `${Math.min(100, (Number(level.size) / maxSize) * 100)}%` : "0%";
        return (
          <p key={level.price} className="relative grid grid-cols-3 gap-1">
            <span className={`absolute inset-y-0 left-0 ${bar}`} style={{ width }} />
            <span className="relative">{formatPrice(level.price, priceDecimals)}</span>
            <span className="relative">{trimDecimal(level.size, sizeDecimals)}</span>
            <span className="relative">{trimDecimal(level.cumulative, sizeDecimals)}</span>
          </p>
        );
      })}
    </div>
  );
}

function TradePane({
  flow,
  priceDecimals,
  sizeDecimals,
}: {
  flow: MarketFlow | null;
  priceDecimals: number;
  sizeDecimals: number;
}) {
  const trades = flow?.recent_trades ?? [];
  const status = tradeFeedLabel(flow?.feed_status);
  return (
    <section aria-label="Operaciones recientes" className="min-w-0 border border-white/10">
      <header className="flex items-center justify-between px-2 py-1 text-[11px] uppercase">
        <span>Operaciones</span>
        <span className="text-[#8a8880]">{status}</span>
      </header>
      {trades.length === 0 ? (
        <p className="px-2 pb-2 text-xs text-[#8a8880]">Sin operaciones recientes.</p>
      ) : (
        <ol className="max-h-48 overflow-auto px-2 pb-2 font-mono text-[11px]">
          {trades.map((trade) => (
            <li key={trade.trade_id} className="grid grid-cols-4 gap-1">
              <span className="text-[#8a8880]">{formatClock(trade.timestamp_ms)}</span>
              <span>{formatPrice(trade.price, priceDecimals)}</span>
              <span>{trimDecimal(trade.quantity, sizeDecimals)}</span>
              <span className={sideTone(trade.aggressor_side)}>{sideWord(trade.aggressor_side)}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

function timelineRows(flow: MarketFlow | null, priceDecimals: number, sizeDecimals: number) {
  if (!flow) return [];
  const rows: { key: string; time: string; label: string; detail: string; tone: string; stamp: number }[] = [];
  for (const trade of flow.large_trades.trades ?? []) {
    rows.push({
      key: `large-${trade.trade_id}`,
      stamp: trade.timestamp_ms,
      time: formatClock(trade.timestamp_ms),
      label: `Grande · ${sideWord(trade.aggressor_side)}`,
      detail: `${formatPrice(trade.price, priceDecimals)} · ${trimDecimal(trade.quantity, sizeDecimals)}`,
      tone: sideTone(trade.aggressor_side),
    });
  }
  for (const event of flow.sweeps.events ?? []) {
    const prices = event.prices;
    const range =
      prices.length > 1
        ? `${formatPrice(prices[0] ?? "", priceDecimals)}–${formatPrice(prices[prices.length - 1] ?? "", priceDecimals)}`
        : "—";
    rows.push({
      key: `sweep-${event.trade_ids.join("-")}`,
      stamp: event.ended_ms,
      time: formatClock(event.ended_ms),
      label: `Barrido ${event.kind === "confirmed" ? "confirmado" : "potencial"} · ${sideWord(event.side)}`,
      detail: `${range} · ${trimDecimal(event.quantity, sizeDecimals)} · ${event.evidence[0] ?? "sin evidencia"}`,
      tone: sideTone(event.side),
    });
  }
  for (const event of flow.absorption.events ?? []) {
    const low = event.price_low;
    const high = event.price_high;
    const range =
      low && high ? `${formatPrice(low, priceDecimals)}–${formatPrice(high, priceDecimals)}` : "—";
    rows.push({
      key: `absorb-${event.started_ms ?? "na"}-${event.aggressive_side}`,
      stamp: event.ended_ms ?? 0,
      time: event.ended_ms ? formatClock(event.ended_ms) : "—",
      label: `Absorción ${event.kind === "confirmed" ? "confirmada" : "potencial"} · ${sideWord(event.aggressive_side)}`,
      detail: `${range} · ${trimDecimal(event.aggressive_quantity, sizeDecimals)} · ${event.evidence[0] ?? "sin evidencia"}`,
      tone: sideTone(event.aggressive_side),
    });
  }
  return rows.sort((left, right) => right.stamp - left.stamp);
}

function bookStatus(book: OrderBookState | null): string {
  if (!book) return "sin datos";
  if (book.status === "live") return "válido";
  if (book.status === "syncing" || book.status === "resyncing") return "sincronizando";
  if (book.status === "invalid") return "inválido";
  if (book.status === "disconnected") return "desconectado";
  return "sin datos";
}

function tradeFeedLabel(status: MarketFlow["feed_status"] | undefined): string {
  if (status === "live") return "confirmado";
  if (status === "stale") return "desactualizado";
  if (status === "invalid") return "inválido";
  if (status === "unavailable") return "sin datos";
  return "sin confirmar";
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

function formatClock(timestampMs: number): string {
  const date = new Date(timestampMs);
  if (Number.isNaN(date.getTime())) return "—";
  return `${date.toISOString().slice(11, 19)} UTC`;
}

function trimDecimal(value: string, decimals: number): string {
  if (!/^-?\d+(\.\d+)?$/.test(value)) return value;
  const negative = value.startsWith("-");
  const raw = negative ? value.slice(1) : value;
  const [whole, fraction = ""] = raw.split(".");
  const kept = fraction.slice(0, Math.max(0, decimals)).replace(/0+$/, "");
  const body = kept.length > 0 ? `${whole}.${kept}` : whole;
  return negative ? `-${body}` : body;
}
