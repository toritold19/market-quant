import { useState } from "react";
import { liveOrderBook } from "@/features/market/order-book-view";
import { formatPrice } from "@/features/market/format";
import { formatInZone } from "@/features/market/session-levels";
import type { ActivityEvent } from "@/features/market/session-levels";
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
  const [tab, setTab] = useState<"book" | "trades">("book");
  return (
    <div className="grid min-w-0 gap-2 p-2">
      <div className="flex gap-1" role="tablist" aria-label="Libro y operaciones">
        <TabButton active={tab === "book"} onClick={() => setTab("book")}>
          Libro
        </TabButton>
        <TabButton active={tab === "trades"} onClick={() => setTab("trades")}>
          Operaciones
        </TabButton>
      </div>
      {tab === "book" ? (
        <BookPane book={book} priceDecimals={priceDecimals} sizeDecimals={sizeDecimals} />
      ) : (
        <TradePane flow={flow} priceDecimals={priceDecimals} sizeDecimals={sizeDecimals} />
      )}
    </div>
  );
}

function TabButton({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: string;
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      className={`border px-2 py-0.5 text-[11px] uppercase ${active ? "border-[#c4a574] text-[#d9d6c8]" : "border-white/10 text-[#8a8880]"}`}
      onClick={onClick}
    >
      {children}
    </button>
  );
}

export function ActivityTimeline({
  events,
  open,
}: {
  events: ActivityEvent[];
  open: boolean;
}) {
  return (
    <details className="border-t border-white/10" open={open}>
      <summary className="cursor-pointer px-3 py-1.5 text-[11px] tracking-wide text-[#8a8880] uppercase">
        Actividad {events.length > 0 ? `· ${events.length}` : ""}
      </summary>
      {events.length === 0 ? (
        <p className="px-3 pb-2 text-xs text-[#8a8880]">Sin eventos con datos de origen.</p>
      ) : (
        <ol className={open ? "max-h-80 overflow-auto px-3 pb-2" : "max-h-40 overflow-auto px-3 pb-2"}>
          {events.map((event) => (
            <li key={event.id} className="border-t border-white/5 py-1 text-[11px]">
              <span className="font-mono text-[#8a8880]">{formatInZone(event.timestampMs, "UTC")} UTC</span>
              <span className={`ml-2 ${event.tone}`}>{event.label}</span>
              <span className="mt-0.5 block text-[#8a8880]">
                Fuente: {event.source}. {event.evidence.join(" · ")}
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
