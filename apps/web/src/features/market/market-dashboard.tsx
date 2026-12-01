import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Attribution } from "@/components/attribution";
import { toChartBar } from "@/features/chart/bars";
import { CandleChart, type CandleChartHandle } from "@/features/chart/candle-chart";
import { ConnectionStatus } from "@/features/market/connection-status";
import {
  formatPercent,
  formatPrice,
  formatUtcStamp,
  kindLabel,
  chooseInitialInstrument,
} from "@/features/market/format";
import { InstrumentSelect } from "@/features/market/instrument-select";
import { acceptMarketFlow } from "@/features/market/flow-view";
import { MarketFlowPanel } from "@/features/market/market-flow-panel";
import { OrderBookDebug } from "@/features/market/order-book-debug";
import { createMarketSession } from "@/features/market/market-session";
import { priceSourceLabel, selectDisplayedPrice } from "@/features/market/price";
import { fetchCandles, fetchExchanges, fetchInstruments } from "@/services/market";
import { openMarketSocket, type MarketSocket } from "@/services/market-socket";
import type {
  Candle,
  ExchangeInfo,
  FeedStatus,
  Instrument,
  MarketFlow,
  OrderBookState,
} from "@/types/market";

export function MarketDashboard() {
  const [exchanges, setExchanges] = useState<ExchangeInfo[]>([]);
  const [exchangeId, setExchangeId] = useState("lighter");
  const [instruments, setInstruments] = useState<Instrument[]>([]);
  const [instrumentId, setInstrumentId] = useState<number | null>(null);
  const [resolution, setResolution] = useState("1m");
  const [catalogAttempt, setCatalogAttempt] = useState(0);
  const [catalogPhase, setCatalogPhase] = useState<"loading" | "ready" | "error">("loading");
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [candlePhase, setCandlePhase] = useState<"idle" | "loading" | "ready" | "empty" | "error">("idle");
  const [candleError, setCandleError] = useState<string | null>(null);
  const [lastCandle, setLastCandle] = useState<Candle | null>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const [feed, setFeed] = useState<FeedStatus>({ connection: "connecting", detail: null });
  const [orderBook, setOrderBook] = useState<OrderBookState | null>(null);
  const [marketFlow, setMarketFlow] = useState<MarketFlow | null>(null);

  const chartRef = useRef<CandleChartHandle>(null);
  const socketRef = useRef<MarketSocket | null>(null);
  // Owned by the socket effect below. A session created during render stays
  // disposed after StrictMode replays that effect's cleanup, and history is dropped.
  const sessionRef = useRef<ReturnType<typeof createMarketSession> | null>(null);
  const instrumentIdRef = useRef<number | null>(instrumentId);
  const exchangeRef = useRef(exchangeId);
  const resolutionRef = useRef(resolution);
  const reloadRef = useRef<() => void>(() => {});

  const exchange = exchanges.find((item) => item.id === exchangeId) ?? null;
  const instrument =
    instruments.find((item) => item.exchange === exchangeId && item.market_id === instrumentId) ??
    null;
  const resolutions = exchange?.resolutions ?? [];

  useEffect(() => {
    const session = createMarketSession();
    sessionRef.current = session;
    const socket = openMarketSocket({
      onStatus: setFeed,
      onCandle: (candle) => {
        const bar = session.acceptCandle(candle);
        if (!bar) return;
        chartRef.current?.upsert(bar);
        setLastCandle(candle);
      },
      onOrderBook: (next) => {
        if (next.exchange !== exchangeRef.current || next.market_id !== instrumentIdRef.current) return;
        setOrderBook(next);
      },
      onMarketFlow: (next) => {
        const accepted = acceptMarketFlow(next, {
          exchange: exchangeRef.current,
          marketId: instrumentIdRef.current ?? -1,
        });
        if (!accepted || instrumentIdRef.current === null) return;
        setMarketFlow(accepted);
      },
      onResync: () => reloadRef.current(),
      onError: (message) => setFeed((current) => ({ ...current, detail: message })),
    });
    socketRef.current = socket;
    return () => {
      session.dispose();
      socket.close();
      socketRef.current = null;
      if (sessionRef.current === session) sessionRef.current = null;
    };
  }, []);

  useEffect(() => {
    reloadRef.current = () => setReloadToken((value) => value + 1);
  }, []);

  useEffect(() => {
    exchangeRef.current = exchangeId;
    instrumentIdRef.current = instrumentId;
    resolutionRef.current = resolution;
  });

  useEffect(() => {
    let cancelled = false;
    Promise.all([fetchExchanges(), fetchInstruments(exchangeId)])
      .then(([nextExchanges, nextInstruments]) => {
        if (cancelled) return;
        const owned = nextInstruments.filter((item) => item.exchange === exchangeId);
        setExchanges(nextExchanges);
        setInstruments(owned);
        const currentInstrumentId = instrumentIdRef.current;
        const nextInstrumentId =
          currentInstrumentId !== null &&
          owned.some((item) => item.market_id === currentInstrumentId)
            ? currentInstrumentId
            : chooseInitialInstrument(owned)?.market_id ?? null;
        if (nextInstrumentId !== currentInstrumentId) {
          chartRef.current?.clear();
          setLastCandle(null);
          setCandlePhase(nextInstrumentId === null ? "idle" : "loading");
        }
        setInstrumentId(nextInstrumentId);
        const currentResolution = resolutionRef.current;
        const available = nextExchanges.find((item) => item.id === exchangeId)?.resolutions ?? [];
        const nextResolution = available.includes(currentResolution)
          ? currentResolution
          : available.includes("1m")
            ? "1m"
            : available[0] ?? currentResolution;
        if (nextResolution !== currentResolution) {
          chartRef.current?.clear();
          setLastCandle(null);
          setCandlePhase("loading");
        }
        setResolution(nextResolution);
        setCatalogPhase("ready");
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setCatalogPhase("error");
        setCatalogError(error instanceof Error ? error.message : "Instrument discovery failed");
      });
    return () => {
      cancelled = true;
    };
  }, [exchangeId, catalogAttempt]);

  useEffect(() => {
    const session = sessionRef.current;
    if (!session || instrumentId === null) {
      session?.clear();
      return;
    }
    const marketId = instrumentId;
    const priceDecimals = instrument?.price_decimals ?? 2;
    const { requestId, switched } = session.select({
      exchange: exchangeId,
      marketId,
      resolution,
    });
    if (switched) {
      chartRef.current?.clear();
    }
    let active = true;
    socketRef.current?.subscribe(exchangeId, marketId, resolution);
    fetchCandles(exchangeId, marketId, resolution)
      .then((candles) => {
        if (!active || !session.isCurrent(requestId)) return;
        const bars = candles.flatMap((candle) => {
          const bar = toChartBar(candle);
          return bar ? [bar] : [];
        });
        chartRef.current?.setCandles(bars, priceDecimals);
        const pending = session.pendingBar(bars.at(-1)?.time ?? null);
        if (pending) chartRef.current?.upsert(pending);
        const latest = candles.at(-1) ?? null;
        setLastCandle((current) => {
          if (!session.isCurrent(requestId)) return current;
          if (!latest) return current;
          if (
            !current ||
            current.exchange !== exchangeId ||
            current.market_id !== marketId ||
            current.resolution !== resolution
          ) {
            return latest;
          }
          return current.open_time_ms >= latest.open_time_ms ? current : latest;
        });
        setCandleError(null);
        setCandlePhase(bars.length === 0 ? "empty" : "ready");
      })
      .catch((error: unknown) => {
        if (!active || !session.isCurrent(requestId)) return;
        setCandleError(error instanceof Error ? error.message : "Candle history failed");
        setCandlePhase((phase) => (phase === "ready" ? "ready" : "error"));
      });
    return () => {
      active = false;
    };
  }, [exchangeId, instrumentId, instrument?.price_decimals, resolution, reloadToken]);

  const flowForSelection =
    marketFlow === null || instrumentId === null
      ? null
      : acceptMarketFlow(marketFlow, { exchange: exchangeId, marketId: instrumentId });
  const tradeIsCurrent = flowForSelection?.feed_status === "live";
  const tradeIsStale = flowForSelection?.feed_status === "stale";
  const displayed = selectDisplayedPrice({
    lastTradePrice:
      flowForSelection && (tradeIsCurrent || tradeIsStale) ? flowForSelection.last_trade_price : null,
    candleClose: lastCandle?.close ?? null,
    snapshotLastTradePrice: instrument?.last_trade_price ?? null,
  });
  const price = displayed.price;
  const change = instrument?.daily_price_change ?? null;
  const changeValue = change === null ? null : Number(change);

  return (
    <div className="flex h-full min-h-0 flex-col overflow-y-auto">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b px-4 py-3 sm:px-6">
        <div>
          <p className="text-xs tracking-[0.16em] text-muted-foreground uppercase">Public markets</p>
          <h1 className="text-lg font-medium tracking-tight">Market Intelligence</h1>
        </div>
        <ConnectionStatus status={feed} />
      </header>

      <section className="grid gap-4 border-b px-4 py-4 sm:px-6 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end">
        <div className="grid gap-3 sm:grid-cols-[10rem_minmax(0,18rem)_minmax(0,1fr)] sm:items-end">
          <label className="grid gap-1 text-xs text-muted-foreground">
            Exchange
            <select
              aria-label="Exchange"
              className="h-8 rounded-lg border border-input bg-background px-2 text-sm text-foreground"
              value={exchangeId}
              disabled={catalogPhase === "loading"}
              onChange={(event) => {
                setCatalogPhase("loading");
                setCatalogError(null);
                setMarketFlow(null);
                setOrderBook(null);
                setInstrumentId(null);
                setExchangeId(event.target.value);
              }}
            >
              {(exchanges.length > 0 ? exchanges : [{ id: exchangeId, name: "Loading…", resolutions: [] }]).map(
                (item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ),
              )}
            </select>
          </label>
          <div className="grid gap-1 text-xs text-muted-foreground">
            Instrument
            <InstrumentSelect
              instruments={instruments}
              selectedId={instrumentId}
              disabled={catalogPhase !== "ready"}
              exchange={exchangeId}
              onSelect={(next) => {
                chartRef.current?.clear();
                setLastCandle(null);
                setMarketFlow(null);
                setOrderBook(null);
                setCandlePhase("loading");
                setInstrumentId(next.market_id);
              }}
            />
          </div>
          <div className="grid gap-1 text-xs text-muted-foreground">
            Timeframe
            <div className="flex flex-wrap gap-1" role="group" aria-label="Timeframe">
              {resolutions.map((item) => (
                <Button
                  key={item}
                  size="sm"
                  variant={item === resolution ? "default" : "outline"}
                  aria-pressed={item === resolution}
                  onClick={() => {
                    if (item === resolution) return;
                    chartRef.current?.clear();
                    setLastCandle(null);
                    setCandlePhase("loading");
                    setResolution(item);
                  }}
                >
                  {item}
                </Button>
              ))}
            </div>
          </div>
        </div>

        <div className="min-w-44">
          <p className="text-xs text-muted-foreground uppercase">
            {priceSourceLabel(displayed.source)}
            {tradeIsStale && displayed.source === "last_trade" ? " · stale" : ""}
          </p>
          <p className="font-mono text-3xl leading-none tabular-nums">
            {price && instrument ? formatPrice(price, instrument.price_decimals) : "—"}
          </p>
          <p className="mt-1 text-sm text-muted-foreground">
            {instrument
              ? `${instrument.symbol} · ${kindLabel(instrument.kind)} · market ${instrument.market_id}`
              : "Waiting for an instrument"}
          </p>
          {change !== null && changeValue !== null && Number.isFinite(changeValue) ? (
            <p className={changeValue >= 0 ? "text-sm text-[#2fad90]" : "text-sm text-[#d4655b]"}>
              {formatPercent(change)} 24h
            </p>
          ) : null}
          {lastCandle ? (
            <p className="text-xs text-muted-foreground">{formatUtcStamp(lastCandle.open_time)}</p>
          ) : null}
        </div>
      </section>

      <MarketFlowPanel
        flow={flowForSelection}
        priceDecimals={instrument?.price_decimals ?? 2}
      />

      <section className="relative min-h-[420px] flex-1">
        <CandleChart ref={chartRef} />
        <p className="pointer-events-none absolute bottom-8 left-14 text-[11px] tracking-wide text-muted-foreground uppercase">
          Volume
        </p>
        {catalogPhase === "loading" ? <Overlay title="Discovering instruments" /> : null}
        {catalogPhase === "error" ? (
          <Overlay
            title="Market data is unavailable"
            detail={catalogError}
            actionLabel="Try again"
            onAction={() => {
              setCatalogPhase("loading");
              setCatalogError(null);
              setCatalogAttempt((value) => value + 1);
            }}
          />
        ) : null}
        {catalogPhase === "ready" && instruments.length === 0 ? (
          <Overlay title="No active instruments were returned" />
        ) : null}
        {catalogPhase === "ready" && candlePhase === "loading" ? <Overlay title="Loading candles" /> : null}
        {catalogPhase === "ready" && candlePhase === "empty" ? (
          <Overlay title="No candles in this window" />
        ) : null}
        {catalogPhase === "ready" && candlePhase === "error" ? (
          <Overlay
            title="Candle history failed"
            detail={candleError}
            actionLabel="Reload"
            onAction={() => setReloadToken((value) => value + 1)}
          />
        ) : null}
      </section>
      <OrderBookDebug
        book={
          orderBook !== null &&
          orderBook.exchange === exchangeId &&
          orderBook.market_id === instrumentId
            ? orderBook
            : null
        }
        priceDecimals={instrument?.price_decimals ?? 2}
      />
      <Attribution />
    </div>
  );
}

function Overlay({
  title,
  detail,
  actionLabel,
  onAction,
}: {
  title: string;
  detail?: string | null;
  actionLabel?: string;
  onAction?: () => void;
}) {
  return (
    <div className="absolute inset-0 flex items-center justify-center bg-background/75 p-6">
      <div className="max-w-md text-center">
        <p className="text-base">{title}</p>
        {detail ? <p className="mt-1 text-sm text-muted-foreground">{detail}</p> : null}
        {actionLabel && onAction ? (
          <Button className="mt-4" variant="outline" onClick={onAction}>
            {actionLabel}
          </Button>
        ) : null}
      </div>
    </div>
  );
}
