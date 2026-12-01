import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { MarketFlowPanel } from "@/features/market/market-flow-panel";
import type { MarketFlow, MetricStatus } from "@/types/market";

function flow(status: MetricStatus, quantity: string | null): MarketFlow {
  return {
    exchange: "lighter",
    market_id: 1,
    instrument: "ETH",
    last_trade_price: status === "live" || status === "stale" ? "15" : null,
    feed_status: status,
    volume: {
      status,
      unit: "base",
      windows: [
        {
          window_ms: 60_000,
          status,
          base_quantity: quantity,
          trade_count: quantity === null ? null : 2,
          usd_amount: null,
        },
      ],
      activity: quantity === null ? null : ["1", "1"],
    },
    large_trades: {
      status,
      threshold: "8",
      threshold_kind: "percentile",
      sample_size: 20,
      minimum_sample: 20,
      percentile: "0.95",
      window_ms: 60_000,
      trades:
        status === "live"
          ? [
              {
                trade_id: "1",
                timestamp_ms: Date.UTC(2026, 10, 30, 15, 0, 0),
                price: "15",
                quantity: "9",
                aggressor_side: "buy",
              },
            ]
          : [],
    },
    liquidity: {
      status: status === "live" ? "live" : "invalid",
      unit: "base",
      best_bid: "14.5",
      best_ask: "15.5",
      spread: "1",
      mid_price: "15",
      window_ms: 60_000,
      ranges: [
        { range: "0.001", bid_depth: "4", ask_depth: "2", ratio: "2", imbalance: "0.333" },
      ],
    },
    sweeps: { status, window_ms: 60_000, events: [] },
    absorption: { status: "unavailable", window_ms: 60_000, events: [] },
    delta: {
      status,
      cvd_status: status,
      window_ms: 60_000,
      unit: "base",
      delta: "1.25",
      buy_quantity: "2",
      sell_quantity: "0.75",
      known_side_percent: "0.5",
      cvd: "1.25",
      cvd_points: [
        { timestamp_ms: 1, cvd: "1" },
        { timestamp_ms: 2, cvd: "1.25" },
      ],
    },
  };
}

describe("market flow panel", () => {
  afterEach(() => {
    cleanup();
  });

  it("shows a live executed quantity and explains the metric", () => {
    render(<MarketFlowPanel flow={flow("live", "3.5")} priceDecimals={2} />);
    const volume = screen.getByRole("article", { name: "Volumen" });
    expect(volume).toHaveAttribute("data-status", "live");
    expect(volume).toHaveTextContent("3.5");
    expect(volume).toHaveTextContent("cantidad base");
    expect(volume).toHaveTextContent("en vivo");
    expect(volume).toHaveTextContent("1m");
    expect(screen.getByRole("article", { name: "Grandes operaciones" })).toHaveTextContent("1m");
    expect(screen.getByRole("article", { name: "Liquidez esperando" })).toHaveTextContent("1m");
    expect(screen.getByRole("article", { name: "Delta / CVD" })).toHaveTextContent("1m");
    expect(screen.getByRole("article", { name: "Barridos" })).toHaveTextContent("1m");
    expect(screen.getByRole("article", { name: "Absorción" })).toHaveTextContent("1m");
    expect(screen.getByRole("article", { name: "Barridos" })).not.toHaveTextContent("1 s");
    expect(screen.getByRole("article", { name: "Absorción" })).not.toHaveTextContent("5 s");
    expect(volume).not.toHaveTextContent("5m");
    expect(screen.getByRole("img", { name: "Cantidad base por tramo" })).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Cantidad base de operaciones ejecutadas/ }),
    ).toBeInTheDocument();
    const liquidity = screen.getByRole("article", { name: "Liquidez esperando" });
    expect(liquidity).toHaveTextContent("Compra");
    expect(liquidity).toHaveTextContent("profundidad compra 4");
    expect(screen.getByRole("img", { name: "Profundidad de compra y de venta" })).toBeInTheDocument();
    expect(screen.getByText(/compra · 15.00/)).toHaveClass("text-[#3d9b86]");
    expect(screen.getByRole("img", { name: "Tamaño de las operaciones grandes" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "CVD de la sesión" })).toBeInTheDocument();
  });

  it("labels a stale quantity as stale and hides unavailable numbers", () => {
    const { rerender } = render(<MarketFlowPanel flow={flow("stale", "3.5")} priceDecimals={2} />);
    const stale = screen.getByRole("article", { name: "Volumen" });
    expect(stale).toHaveAttribute("data-status", "stale");
    expect(stale).toHaveTextContent("3.5");
    expect(stale).toHaveTextContent("desactualizado");
    expect(stale).not.toHaveAttribute("data-status", "live");
    expect(screen.getByRole("img", { name: "Cantidad base por tramo" })).toBeInTheDocument();

    rerender(<MarketFlowPanel flow={flow("unavailable", "9.99")} priceDecimals={2} />);
    const hidden = screen.getByRole("article", { name: "Volumen" });
    expect(hidden).toHaveAttribute("data-status", "unavailable");
    expect(hidden).toHaveTextContent("no disponible");
    expect(hidden).not.toHaveTextContent("9.99");
    expect(hidden).toHaveTextContent("—");
    expect(screen.queryByRole("img", { name: "Cantidad base por tramo" })).not.toBeInTheDocument();
    expect(screen.getByRole("article", { name: "Liquidez esperando" })).not.toHaveTextContent("14.50");
    expect(screen.queryByRole("img", { name: "Profundidad de compra y de venta" })).not.toBeInTheDocument();
    expect(screen.getByRole("article", { name: "Delta / CVD" })).not.toHaveTextContent("1.25");
    expect(screen.queryByRole("img", { name: "CVD de la sesión" })).not.toBeInTheDocument();
  });

  it("starts empty instead of inventing readings", () => {
    render(<MarketFlowPanel flow={null} priceDecimals={2} />);
    expect(screen.getByRole("article", { name: "Barridos" })).toHaveAttribute(
      "data-status",
      "initializing",
    );
    expect(screen.getByRole("article", { name: "Absorción" })).toHaveTextContent("—");
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    expect(screen.queryByText("0")).not.toBeInTheDocument();
  });
});
