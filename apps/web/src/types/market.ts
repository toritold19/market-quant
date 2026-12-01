export type ExchangeInfo = {
  id: string;
  name: string;
  resolutions: string[];
};

export type Instrument = {
  exchange: string;
  symbol: string;
  market_id: number;
  kind: string;
  status: string;
  price_decimals: number;
  size_decimals: number;
  quote_asset_id?: number | null;
  min_base_amount: string;
  min_quote_amount: string;
  last_trade_price: string | null;
  daily_quote_volume: string | null;
  daily_base_volume: string | null;
  daily_price_change: string | null;
  hidden: boolean;
};

export type Candle = {
  exchange: string;
  market_id: number;
  resolution: string;
  open_time: string;
  open_time_ms: number;
  open: string;
  high: string;
  low: string;
  close: string;
  base_volume: string;
  quote_volume: string;
  last_trade_id: number | null;
};

export type OrderBookStatus = "syncing" | "live" | "invalid" | "resyncing" | "disconnected";

export type OrderBookLevel = {
  price: string;
  size: string;
  cumulative: string;
};

export type OrderBookState = {
  exchange: string;
  market_id: number;
  status: OrderBookStatus;
  nonce: number | null;
  best_bid: string | null;
  best_ask: string | null;
  spread: string | null;
  mid_price: string | null;
  bids: OrderBookLevel[];
  asks: OrderBookLevel[];
  detail: string | null;
};

export type FeedConnection = "connecting" | "connected" | "reconnecting" | "disconnected";

export type FeedStatus = {
  connection: FeedConnection;
  detail: string | null;
};

export type MetricStatus = "live" | "stale" | "unavailable" | "initializing" | "invalid";

export type AggressorSide = "buy" | "sell" | "unknown";

export type VolumeWindow = {
  window_ms: number;
  status: MetricStatus;
  base_quantity: string | null;
  trade_count: number | null;
  usd_amount: string | null;
};

export type VolumeReading = {
  status: MetricStatus;
  unit: "base";
  windows: VolumeWindow[];
  activity: string[] | null;
};

export type LargeTrade = {
  trade_id: string;
  timestamp_ms: number;
  price: string;
  quantity: string;
  aggressor_side: AggressorSide;
};

export type LargeTrades = {
  status: MetricStatus;
  threshold: string | null;
  threshold_kind: "percentile" | "absolute" | null;
  sample_size: number;
  minimum_sample: number;
  percentile: string | null;
  window_ms?: number;
  trades: LargeTrade[];
};

export type DepthRange = {
  range: string;
  bid_depth: string | null;
  ask_depth: string | null;
  ratio: string | null;
  imbalance: string | null;
};

export type LiquidityReading = {
  status: MetricStatus;
  unit: "base";
  best_bid: string | null;
  best_ask: string | null;
  spread: string | null;
  mid_price: string | null;
  window_ms?: number;
  ranges: DepthRange[];
};

export type SweepEvent = {
  kind: "confirmed" | "heuristic";
  side: "buy" | "sell";
  trade_ids: string[];
  prices: string[];
  quantity: string;
  started_ms: number;
  ended_ms: number;
  evidence: string[];
};

export type Sweeps = {
  status: MetricStatus;
  window_ms: number;
  events: SweepEvent[];
};

export type AbsorptionEvent = {
  kind: "confirmed" | "potential";
  aggressive_side: "buy" | "sell";
  aggressive_quantity: string;
  other_quantity: string;
  price_progress: string;
  started_ms?: number;
  ended_ms?: number;
  price_low?: string;
  price_high?: string;
  evidence: string[];
};

export type RecentTrade = {
  trade_id: string;
  timestamp_ms: number;
  price: string;
  quantity: string;
  aggressor_side: AggressorSide;
};

export type Absorption = {
  status: MetricStatus;
  window_ms: number;
  events: AbsorptionEvent[];
};

export type CvdPoint = {
  timestamp_ms: number;
  cvd: string;
};

export type DeltaReading = {
  status: MetricStatus;
  cvd_status: MetricStatus;
  window_ms: number;
  unit: "base";
  delta: string | null;
  buy_quantity: string | null;
  sell_quantity: string | null;
  known_side_percent: string | null;
  cvd: string | null;
  cvd_points: CvdPoint[];
};

export type MarketFlow = {
  exchange: string;
  market_id: number;
  instrument: string | null;
  last_trade_price: string | null;
  feed_status: MetricStatus;
  volume: VolumeReading;
  large_trades: LargeTrades;
  liquidity: LiquidityReading;
  sweeps: Sweeps;
  absorption: Absorption;
  delta: DeltaReading;
  recent_trades?: RecentTrade[];
};
