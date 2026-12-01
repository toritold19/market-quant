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
