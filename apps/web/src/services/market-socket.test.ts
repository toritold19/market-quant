import { afterEach, describe, expect, it, vi } from "vitest";
import { openMarketSocket, shouldResyncHistory } from "@/services/market-socket";

class FakeWebSocket {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;
  static instances: FakeWebSocket[] = [];

  readyState = FakeWebSocket.CONNECTING;
  sent: string[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  url: string;
  private listeners = new Map<string, Array<() => void>>();

  constructor(url: string) {
    this.url = url;
    FakeWebSocket.instances.push(this);
  }

  send(data: string) {
    this.sent.push(data);
  }

  addEventListener(type: string, handler: () => void, options?: { once?: boolean }) {
    const wrapped = () => {
      if (options?.once) {
        const current = this.listeners.get(type) ?? [];
        this.listeners.set(
          type,
          current.filter((item) => item !== wrapped),
        );
      }
      handler();
    };
    const current = this.listeners.get(type) ?? [];
    current.push(wrapped);
    this.listeners.set(type, current);
  }

  open() {
    this.readyState = FakeWebSocket.OPEN;
    this.onopen?.();
    for (const handler of [...(this.listeners.get("open") ?? [])]) handler();
  }

  receive(data: string) {
    this.onmessage?.({ data });
  }

  close() {
    if (this.readyState === FakeWebSocket.CLOSED) return;
    this.readyState = FakeWebSocket.CLOSED;
    this.onclose?.();
  }
}

describe("market socket", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
    FakeWebSocket.instances = [];
  });

  it("sends the latest selection after a reconnect", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("WebSocket", FakeWebSocket);
    const resyncs: number[] = [];
    const socket = openMarketSocket({
      onStatus: () => {},
      onCandle: () => {},
      onResync: () => resyncs.push(1),
      onError: () => {},
    });
    const first = FakeWebSocket.instances[0];
    expect(first).toBeDefined();
    first?.open();
    socket.subscribe("lighter", 1, "1m");
    socket.subscribe("lighter", 2, "5m");
    first?.close();
    await vi.advanceTimersByTimeAsync(1000);
    const second = FakeWebSocket.instances[1];
    second?.open();
    expect(JSON.parse(second?.sent.at(-1) ?? "{}")).toMatchObject({
      type: "subscribe",
      exchange: "lighter",
      market_id: 2,
      resolution: "5m",
    });
    expect(resyncs).toHaveLength(1);
    socket.close();
  });

  it("reloads history when the upstream feed reconnects", () => {
    vi.stubGlobal("WebSocket", FakeWebSocket);
    let resyncs = 0;
    const socket = openMarketSocket({
      onStatus: () => {},
      onCandle: () => {},
      onResync: () => {
        resyncs += 1;
      },
      onError: () => {},
    });
    const current = FakeWebSocket.instances[0];
    current?.open();
    current?.receive(JSON.stringify({ type: "status", connection: "connecting", detail: null }));
    current?.receive(JSON.stringify({ type: "status", connection: "connected", detail: null }));
    expect(resyncs).toBe(0);
    current?.receive(JSON.stringify({ type: "status", connection: "reconnecting", detail: null }));
    current?.receive(JSON.stringify({ type: "status", connection: "connected", detail: null }));
    expect(resyncs).toBe(1);
    expect(shouldResyncHistory("connecting", "connected")).toBe(false);
    socket.close();
  });

  it("delivers order book state separately from candles", () => {
    vi.stubGlobal("WebSocket", FakeWebSocket);
    const candles: string[] = [];
    const books: string[] = [];
    const socket = openMarketSocket({
      onStatus: () => {},
      onCandle: (candle) => candles.push(candle.close),
      onOrderBook: (book) => books.push(book.status),
      onResync: () => {},
      onError: () => {},
    });
    const current = FakeWebSocket.instances[0];
    current?.open();
    current?.receive(
      JSON.stringify({
        type: "order_book",
        order_book: {
          exchange: "lighter",
          market_id: 1,
          status: "invalid",
          nonce: null,
          best_bid: null,
          best_ask: null,
          spread: null,
          mid_price: null,
          bids: [],
          asks: [],
          detail: "nonce gap",
        },
      }),
    );
    current?.receive(
      JSON.stringify({
        type: "candle",
        candle: {
          exchange: "lighter",
          market_id: 1,
          resolution: "1m",
          open_time: "2026-11-30T15:50:00Z",
          open_time_ms: 60_000,
          open: "1",
          high: "1",
          low: "1",
          close: "8",
          base_volume: "1",
          quote_volume: "1",
          last_trade_id: null,
        },
      }),
    );
    expect(books).toEqual(["invalid"]);
    expect(candles).toEqual(["8"]);
    socket.close();
  });

  it("delivers a market flow and rejects an incomplete one", () => {
    vi.stubGlobal("WebSocket", FakeWebSocket);
    const flows: number[] = [];
    const errors: string[] = [];
    openMarketSocket({
      onStatus: () => {},
      onCandle: () => {},
      onMarketFlow: (flow) => flows.push(flow.market_id),
      onResync: () => {},
      onError: (message) => errors.push(message),
    });
    const current = FakeWebSocket.instances[0];
    current?.receive(
      JSON.stringify({
        type: "market_flow",
        flow: {
          exchange: "lighter",
          market_id: 4,
          instrument: "ETH",
          last_trade_price: "10",
          feed_status: "live",
          volume: { status: "live", windows: [] },
          large_trades: { status: "live" },
          liquidity: { status: "live" },
          sweeps: { status: "live" },
          absorption: { status: "unavailable" },
          delta: { status: "live", cvd_status: "live" },
        },
      }),
    );
    current?.receive(JSON.stringify({ type: "market_flow", flow: { market_id: 4 } }));
    expect(flows).toEqual([4]);
    expect(errors).toEqual(["The market service sent a market flow reading that is incomplete"]);
  });

  it("reports a candle subscription only from the subscribed message", () => {
    vi.stubGlobal("WebSocket", FakeWebSocket);
    const channels: string[] = [];
    openMarketSocket({
      onStatus: () => {},
      onCandle: () => {},
      onSubscribed: (channel) => channels.push(`${channel.exchange}:${channel.marketId}:${channel.resolution}`),
      onResync: () => {},
      onError: () => {},
    });
    const current = FakeWebSocket.instances[0];
    current?.receive(
      JSON.stringify({ type: "subscribed", exchange: "lighter", market_id: 1, resolution: "1m" }),
    );
    current?.receive(JSON.stringify({ type: "subscribed", exchange: "lighter" }));
    expect(channels).toEqual(["lighter:1:1m"]);
  });

  it("ignores messages after close and does not reconnect a closed socket", () => {
    vi.useFakeTimers();
    vi.stubGlobal("WebSocket", FakeWebSocket);
    const errors: string[] = [];
    const socket = openMarketSocket({
      onStatus: () => {},
      onCandle: () => {},
      onResync: () => {},
      onError: (message) => errors.push(message),
    });
    const current = FakeWebSocket.instances[0];
    socket.close();
    current?.receive("not-json");
    current?.open();
    expect(errors).toEqual([]);
    expect(FakeWebSocket.instances).toHaveLength(1);
    expect(current?.readyState).toBe(FakeWebSocket.CLOSED);
  });
});
