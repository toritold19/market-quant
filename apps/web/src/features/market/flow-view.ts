import type { MarketFlow, MetricStatus } from "@/types/market";

export type FlowSelection = {
  exchange: string;
  marketId: number;
};

/** Drop a flow for a different instrument. Nothing is substituted. */
export function acceptMarketFlow(flow: MarketFlow, selection: FlowSelection | null): MarketFlow | null {
  if (!selection) return null;
  if (flow.exchange !== selection.exchange || flow.market_id !== selection.marketId) return null;
  return flow;
}

/**
 * Numbers are shown for live and stale readings. Unavailable, initializing,
 * and invalid readings stay empty. A missing value is never replaced with zero.
 */
export function displayMetric(value: string | null | undefined, status: MetricStatus): string | null {
  if (status === "unavailable" || status === "initializing" || status === "invalid") return null;
  if (value === null || value === undefined || value === "") return null;
  return value;
}

export function metricIsStale(status: MetricStatus): boolean {
  return status === "stale";
}
