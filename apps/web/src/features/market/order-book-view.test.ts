import { describe, expect, it } from "vitest";
import { liveOrderBook } from "@/features/market/order-book-view";
import type { OrderBookState } from "@/types/market";

function book(status: OrderBookState["status"]): OrderBookState {
  return {
    exchange: "lighter",
    market_id: 1,
    status,
    nonce: status === "live" ? 10 : null,
    best_bid: "100",
    best_ask: "101",
    spread: "1",
    mid_price: "100.5",
    bids: [{ price: "100", size: "1", cumulative: "1" }],
    asks: [{ price: "101", size: "2", cumulative: "2" }],
    detail: status === "live" ? null : "nonce gap",
  };
}

describe("live order book", () => {
  it("returns levels only while the book is live", () => {
    expect(liveOrderBook(book("live"))?.bids).toHaveLength(1);
    for (const status of ["syncing", "invalid", "resyncing", "disconnected"] as const) {
      expect(liveOrderBook(book(status))).toBeNull();
    }
    expect(liveOrderBook(null)).toBeNull();
  });
});