import type {
  Candle,
  FeedConnection,
  FeedStatus,
  MarketFlow,
  MetricStatus,
  OrderBookState,
} from "@/types/market";

type Listener = {
  onStatus: (status: FeedStatus) => void;
  onCandle: (candle: Candle) => void;
  onOrderBook?: (book: OrderBookState) => void;
  onMarketFlow?: (flow: MarketFlow) => void;
  onSubscribed?: (channel: { exchange: string; marketId: number; resolution: string }) => void;
  onResync: () => void;
  onError: (message: string) => void;
};

export type MarketSocket = {
  subscribe: (exchange: string, marketId: number, resolution: string) => void;
  close: () => void;
};

const FEED_STATES = new Set(["connecting", "connected", "reconnecting", "disconnected"]);
const BOOK_STATES = new Set(["syncing", "live", "invalid", "resyncing", "disconnected"]);
const METRIC_STATES = new Set(["live", "stale", "unavailable", "initializing", "invalid"]);

export function openMarketSocket(listener: Listener): MarketSocket {
  let socket: WebSocket | null = null;
  let stopped = false;
  let sawOpen = false;
  let retryMs = 1000;
  let retryTimer = 0;
  let desired: { exchange: string; marketId: number; resolution: string } | null = null;
  let upstream: FeedConnection | null = null;

  const connect = () => {
    if (stopped) return;
    listener.onStatus({
      connection: sawOpen ? "reconnecting" : "connecting",
      detail: null,
    });
    const next = new WebSocket(socketUrl());
    socket = next;
    next.onopen = () => {
      const resync = sawOpen;
      sawOpen = true;
      retryMs = 1000;
      sendDesired();
      if (resync) listener.onResync();
    };
    next.onmessage = (event) => {
      if (stopped || socket !== next) return;
      handleMessage(String(event.data), listener, (connection) => {
        const previous = upstream;
        upstream = connection;
        if (shouldResyncHistory(previous, connection)) listener.onResync();
      });
    };
    next.onerror = () => {
      if (stopped || socket !== next) return;
      listener.onError("The market stream hit a connection error");
    };
    next.onclose = () => {
      if (stopped || socket !== next) return;
      sawOpen = true;
      listener.onStatus({
        connection: "reconnecting",
        detail: "Connection to the market service closed",
      });
      retryTimer = window.setTimeout(connect, retryMs);
      retryMs = Math.min(retryMs * 2, 15_000);
    };
  };

  const sendDesired = () => {
    if (!socket || socket.readyState !== WebSocket.OPEN || !desired) return;
    socket.send(
      JSON.stringify({
        type: "subscribe",
        exchange: desired.exchange,
        market_id: desired.marketId,
        resolution: desired.resolution,
      }),
    );
  };

  connect();

  return {
    subscribe(exchange, marketId, resolution) {
      desired = { exchange, marketId, resolution };
      sendDesired();
    },
    close() {
      stopped = true;
      window.clearTimeout(retryTimer);
      const current = socket;
      if (!current) return;
      if (current.readyState === WebSocket.CONNECTING) {
        current.addEventListener("open", () => current.close(), { once: true });
        return;
      }
      current.close();
    },
  };
}

function socketUrl(): string {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}/ws`;
}

export function shouldResyncHistory(
  previous: FeedConnection | null,
  next: FeedConnection,
): boolean {
  return previous === "reconnecting" && next === "connected";
}

function handleMessage(
  raw: string,
  listener: Listener,
  onUpstream?: (connection: FeedConnection) => void,
) {
  let payload: unknown;
  try {
    payload = JSON.parse(raw);
  } catch {
    listener.onError("The market service sent a message that is not JSON");
    return;
  }
  if (!isRecord(payload) || typeof payload.type !== "string") return;
  if (payload.type === "status" && isFeedState(payload.connection)) {
    onUpstream?.(payload.connection);
    listener.onStatus({
      connection: payload.connection,
      detail: typeof payload.detail === "string" ? payload.detail : null,
    });
    return;
  }
  if (payload.type === "error" && typeof payload.message === "string") {
    listener.onError(payload.message);
    return;
  }
  if (
    payload.type === "subscribed" &&
    typeof payload.exchange === "string" &&
    typeof payload.market_id === "number" &&
    typeof payload.resolution === "string"
  ) {
    listener.onSubscribed?.({
      exchange: payload.exchange,
      marketId: payload.market_id,
      resolution: payload.resolution,
    });
    return;
  }
  if (payload.type === "candle" && isCandle(payload.candle)) {
    listener.onCandle(payload.candle);
    return;
  }
  if (payload.type === "order_book" && isOrderBook(payload.order_book)) {
    listener.onOrderBook?.(payload.order_book);
    return;
  }
  if (payload.type === "market_flow") {
    if (isMarketFlow(payload.flow)) listener.onMarketFlow?.(payload.flow);
    else listener.onError("The market service sent a market flow reading that is incomplete");
  }
}

function isFeedState(value: unknown): value is FeedStatus["connection"] {
  return typeof value === "string" && FEED_STATES.has(value);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isOrderBook(value: unknown): value is OrderBookState {
  if (!isRecord(value)) return false;
  if (typeof value.exchange !== "string" || typeof value.market_id !== "number") return false;
  if (typeof value.status !== "string" || !BOOK_STATES.has(value.status)) return false;
  if (!isLevelList(value.bids) || !isLevelList(value.asks)) return false;
  return (
    isNullableString(value.best_bid) &&
    isNullableString(value.best_ask) &&
    isNullableString(value.spread) &&
    isNullableString(value.mid_price) &&
    (value.nonce === null || typeof value.nonce === "number") &&
    (value.detail === null || typeof value.detail === "string" || value.detail === undefined)
  );
}

function isLevelList(value: unknown): value is OrderBookState["bids"] {
  if (!Array.isArray(value)) return false;
  return value.every(
    (level) =>
      isRecord(level) &&
      typeof level.price === "string" &&
      typeof level.size === "string" &&
      typeof level.cumulative === "string",
  );
}

function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === "string";
}

function isStatus(value: unknown): value is MetricStatus {
  return typeof value === "string" && METRIC_STATES.has(value);
}

function isMarketFlow(value: unknown): value is MarketFlow {
  if (!isRecord(value)) return false;
  if (typeof value.exchange !== "string" || typeof value.market_id !== "number") return false;
  if (!isStatus(value.feed_status)) return false;
  if (!isNullableString(value.last_trade_price)) return false;
  if (!(value.instrument === null || typeof value.instrument === "string")) return false;
  return (
    isMetric(value.volume) &&
    isWindows(value.volume) &&
    isMetric(value.large_trades) &&
    isMetric(value.liquidity) &&
    isMetric(value.sweeps) &&
    isMetric(value.absorption) &&
    isMetric(value.delta) &&
    isStatus(value.delta.cvd_status)
  );
}

function isMetric(value: unknown): value is { status: MetricStatus } & Record<string, unknown> {
  return isRecord(value) && isStatus(value.status);
}

function isWindows(value: { status: MetricStatus } & Record<string, unknown>): boolean {
  return Array.isArray(value.windows);
}

function isCandle(value: unknown): value is Candle {
  if (!isRecord(value)) return false;
  return (
    typeof value.exchange === "string" &&
    typeof value.market_id === "number" &&
    typeof value.resolution === "string" &&
    typeof value.open_time === "string" &&
    typeof value.open_time_ms === "number" &&
    typeof value.open === "string" &&
    typeof value.high === "string" &&
    typeof value.low === "string" &&
    typeof value.close === "string" &&
    typeof value.base_volume === "string" &&
    typeof value.quote_volume === "string"
  );
}
