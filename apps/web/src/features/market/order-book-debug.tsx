import { formatPrice } from "@/features/market/format";
import { liveOrderBook } from "@/features/market/order-book-view";
import type { OrderBookState } from "@/types/market";

const VISIBLE_LEVELS = 8;

export function OrderBookDebug({
  book,
  priceDecimals,
}: {
  book: OrderBookState | null;
  priceDecimals: number;
}) {
  const live = liveOrderBook(book);
  const status = book?.status ?? "waiting";
  return (
    <section
      aria-label="Order book debug"
      className="border-t px-4 py-3 text-xs text-muted-foreground sm:px-6"
    >
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <p className="tracking-[0.14em] uppercase">Order book</p>
        <p>
          Status <span className="font-mono text-foreground">{status}</span>
          {book?.detail ? <span className="ml-2">{book.detail}</span> : null}
        </p>
      </div>
      {live ? (
        <div className="grid gap-3 sm:grid-cols-[12rem_minmax(0,1fr)_minmax(0,1fr)]">
          <dl className="grid grid-cols-2 gap-x-3 gap-y-1 font-mono text-foreground">
            <dt>Bid</dt>
            <dd>{formatOptional(live.best_bid, priceDecimals)}</dd>
            <dt>Ask</dt>
            <dd>{formatOptional(live.best_ask, priceDecimals)}</dd>
            <dt>Spread</dt>
            <dd>{formatOptional(live.spread, priceDecimals)}</dd>
            <dt>Mid</dt>
            <dd>{formatOptional(live.mid_price, priceDecimals)}</dd>
          </dl>
          <LevelList title="Bids" levels={live.bids} priceDecimals={priceDecimals} />
          <LevelList title="Asks" levels={live.asks} priceDecimals={priceDecimals} />
        </div>
      ) : (
        <p>The order book is not live.</p>
      )}
    </section>
  );
}

function LevelList({
  title,
  levels,
  priceDecimals,
}: {
  title: string;
  levels: OrderBookState["bids"];
  priceDecimals: number;
}) {
  const shown = levels.slice(0, VISIBLE_LEVELS);
  return (
    <div>
      <p className="mb-1 uppercase">{title}</p>
      {shown.length === 0 ? (
        <p>No levels</p>
      ) : (
        <ol className="grid gap-0.5 font-mono text-foreground">
          {shown.map((level) => (
            <li key={level.price} className="grid grid-cols-3 gap-2">
              <span>{formatPrice(level.price, priceDecimals)}</span>
              <span>{level.size}</span>
              <span>{level.cumulative}</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

function formatOptional(value: string | null, decimals: number): string {
  return value === null ? "—" : formatPrice(value, decimals);
}
