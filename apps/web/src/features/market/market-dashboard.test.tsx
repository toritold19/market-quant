import { StrictMode, useImperativeHandle, type Ref } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CandleChartHandle } from "@/features/chart/candle-chart";
import type { ChartBar } from "@/features/chart/bars";
import { MarketDashboard } from "@/features/market/market-dashboard";
import type { Candle, Instrument } from "@/types/market";

const chartEvents = vi.hoisted(() => [] as Array<{ type: string; times: number[] }>);

vi.mock("@/features/chart/candle-chart", () => {
  return {
    CandleChart: ({ ref }: { ref?: Ref<CandleChartHandle> }) => {
      useImperativeHandle(ref, () => ({
        clear() {
          chartEvents.push({ type: "clear", times: [] });
        },
        setCandles(bars: ChartBar[]) {
          chartEvents.push({ type: "set", times: bars.map((bar) => bar.time) });
        },
        upsert(bar: ChartBar) {
          chartEvents.push({ type: "upsert", times: [bar.time] });
        },
      }));
      return <div data-testid="chart" />;
    },
  };
});

class FakeWebSocket {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;
  static latest: FakeWebSocket | null = null;

  readyState = FakeWebSocket.CONNECTING;
  sent: string[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  url: string;

  constructor(url: string) {
    this.url = url;
    FakeWebSocket.latest = this;
  }

  send(data: string) {
    this.sent.push(data);
  }

  addEventListener() {}

  open() {
    this.readyState = FakeWebSocket.OPEN;
    this.onopen?.();
  }

  receive(data: string) {
    this.onmessage?.({ data });
  }

  close() {
    this.readyState = FakeWebSocket.CLOSED;
    this.onclose?.();
  }
}

function instrument(): Instrument {
  return {
    exchange: "lighter",
    symbol: "ETH",
    market_id: 1,
    kind: "perp",
    status: "active",
    price_decimals: 2,
    size_decimals: 2,
    quote_asset_id: 3,
    min_base_amount: "1",
    min_quote_amount: "1",
    last_trade_price: "9",
    daily_quote_volume: "10",
    daily_base_volume: "1",
    daily_price_change: null,
    hidden: false,
  };
}

function candle(resolution: string, openTimeMs: number, close: string): Candle {
  return {
    exchange: "lighter",
    market_id: 1,
    resolution,
    open_time: "2026-11-30T15:50:00Z",
    open_time_ms: openTimeMs,
    open: close,
    high: close,
    low: close,
    close,
    base_volume: "1",
    quote_volume: "1",
    last_trade_id: 1,
  };
}

describe("market dashboard races", () => {
  afterEach(() => {
    chartEvents.length = 0;
    vi.unstubAllGlobals();
    FakeWebSocket.latest = null;
  });

  it("applies the newest history and ignores an older instrument update", async () => {
    const user = userEvent.setup();
    const waiting = new Map<string, Array<(candles: Candle[]) => void>>();
    vi.stubGlobal("WebSocket", FakeWebSocket);
    vi.stubGlobal("fetch", (input: string) => {
      const path = String(input);
      if (path.startsWith("/api/exchanges")) {
        return json([{ id: "lighter", name: "Lighter", resolutions: ["1m", "5m"] }]);
      }
      if (path.startsWith("/api/instruments")) return json([instrument()]);
      if (path.startsWith("/api/candles")) {
        const url = new URL(path, "http://test");
        const key = `${url.searchParams.get("market_id")}:${url.searchParams.get("resolution")}`;
        return new Promise((resolve) => {
          const pending = waiting.get(key) ?? [];
          pending.push((candles) => resolve(jsonBody(candles)));
          waiting.set(key, pending);
        });
      }
      return json([]);
    });

    const view = render(<MarketDashboard />);
    await waitFor(() => expect(waiting.get("1:1m")?.length).toBe(1));
    FakeWebSocket.latest?.open();
    await user.click(screen.getByRole("button", { name: "5m" }));
    await waitFor(() => expect(waiting.get("1:5m")?.length).toBe(1));

    FakeWebSocket.latest?.receive(JSON.stringify({ type: "candle", candle: candle("1m", 60_000, "1") }));
    FakeWebSocket.latest?.receive(
      JSON.stringify({ type: "candle", candle: candle("5m", 300_000, "8") }),
    );
    waiting.get("1:5m")?.[0]?.([candle("5m", 240_000, "4")]);
    waiting.get("1:1m")?.[0]?.([candle("1m", 60_000, "1")]);

    await waitFor(() => expect(chartEvents.some((event) => event.type === "set")).toBe(true));
    const sets = chartEvents.filter((event) => event.type === "set");
    expect(sets).toHaveLength(1);
    expect(sets[0]?.times).toEqual([240]);
    expect(chartEvents.some((event) => event.type === "upsert" && event.times[0] === 300)).toBe(true);
    expect(chartEvents.some((event) => event.times[0] === 60)).toBe(false);
    expect(screen.getByText("Candle close")).toBeInTheDocument();

    view.unmount();
    FakeWebSocket.latest?.receive(
      JSON.stringify({ type: "candle", candle: candle("5m", 360_000, "9") }),
    );
    expect(chartEvents.some((event) => event.times[0] === 360)).toBe(false);
  });

  it("applies candle history after StrictMode replays the socket effect", async () => {
    const waiting = new Map<string, Array<(candles: Candle[]) => void>>();
    vi.stubGlobal("WebSocket", FakeWebSocket);
    vi.stubGlobal("fetch", (input: string) => {
      const path = String(input);
      if (path.startsWith("/api/exchanges")) {
        return json([{ id: "lighter", name: "Lighter", resolutions: ["1m", "5m"] }]);
      }
      if (path.startsWith("/api/instruments")) return json([instrument()]);
      if (path.startsWith("/api/candles")) {
        const url = new URL(path, "http://test");
        const key = `${url.searchParams.get("market_id")}:${url.searchParams.get("resolution")}`;
        return new Promise((resolve) => {
          const pending = waiting.get(key) ?? [];
          pending.push((candles) => resolve(jsonBody(candles)));
          waiting.set(key, pending);
        });
      }
      return json([]);
    });

    render(
      <StrictMode>
        <MarketDashboard />
      </StrictMode>,
    );
    await waitFor(() => expect(waiting.get("1:1m")?.length).toBeGreaterThan(0));
    for (const resolve of waiting.get("1:1m") ?? []) {
      resolve([candle("1m", 60_000, "1")]);
    }

    await waitFor(() => expect(chartEvents.some((event) => event.type === "set")).toBe(true));
    expect(screen.queryByText("Loading candles")).not.toBeInTheDocument();
    expect(chartEvents.filter((event) => event.type === "set").at(-1)?.times).toEqual([60]);
  });
});

function json(body: unknown): Promise<Response> {
  return Promise.resolve(jsonBody(body));
}

function jsonBody(body: unknown): Response {
  return {
    ok: true,
    json: async () => body,
  } as Response;
}
