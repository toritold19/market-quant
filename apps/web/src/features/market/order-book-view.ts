import type { OrderBookState } from "@/types/market";

/** Levels are shown only while the book is live. Any other status hides them. */
export function liveOrderBook(book: OrderBookState | null): OrderBookState | null {
  if (!book || book.status !== "live") return null;
  return book;
}
