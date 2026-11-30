import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Attribution } from "@/components/attribution";
import {
  canApplyBar,
  toChartBar,
  type ChartBar,
} from "@/features/chart/bars";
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
import { fetchCandles, fetchExchanges, fetchInstruments } from "@/services/market";
import { openMarketSocket, type MarketSocket } from "@/services/market-socket";
import type { Candle, ExchangeInfo, FeedStatus, Instrument } from "@/types/market";

type Selection = {
  exchange: string;
  marketId: number;
  resolution: string;
};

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

  const chartRef = useRef<CandleChartHandle>(null);
  const socketRef = useRef<MarketSocket | null>(null);
  const selectionRef = useRef<Selection | null>(null);
  const instrumentIdRef = useRef<number | null>(instrumentId);
  const resolutionRef = useRef(resolution);
  const pendingLive = useRef<ChartBar | null>(null);
  const reloadRef = useRef<() => void>(() => {});
  const requestRef = useRef(0);

  const exchange = exchanges.find((item) => item.id === exchangeId) ?? null;
  const instrument = instruments.find((item) => item.market_id === instrumentId) ?? null;
  const resolutions = exchange?.resolutions ?? [];

  useEffect(() => {
    const socket = openMarketSocket({
      onStatus: setFeed,
      onCandle: (candle) => {
        const current = selectionRef.current;
        if (!current) return;
        if (
          candle.exchange !== current.exchange ||
          candle.market_id !== current.marketId ||
          candle.resolution !== current.resolution
        ) {
          return;
        }
        const bar = toChartBar(candle);
        if (!bar) return;
        pendingLive.current = bar;
        chartRef.current?.upsert(bar);
        setLastCandle(candle);
      },
      onResync: () => reloadRef.current(),
      onError: (message) => setFeed((current) => ({ ...current, detail: message })),
    });
    socketRef.current = socket;
    return () => {
      socket.close();
      socketRef.current = null;
    };
  }, []);

  useEffect(() => {
    reloadRef.current = () => setReloadToken((value) => value + 1);
  }, []);

  useEffect(() => {
    instrumentIdRef.current = instrumentId;
    resolutionRef.current = resolution;
  });

  useEffect(() => {
    let cancelled = false;
    Promise.all([fetchExchanges(), fetchInstruments(exchangeId)])
      .then(([nextExchanges, nextInstruments]) => {
        if (cancelled) return;
        setExchanges(nextExchanges);
        setInstruments(nextInstruments);
        const currentInstrumentId = instrumentIdRef.current;
        const nextInstrumentId =
          currentInstrumentId !== null &&
          nextInstruments.some((item) => item.market_id === currentInstrumentId)
            ? currentInstrumentId
            : chooseInitialInstrument(nextInstruments)?.market_id ?? null;
        if (nextInstrumentId !== currentInstrumentId) {
          pendingLive.current = null;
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
          pendingLive.current = null;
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
    if (instrumentId === null) return;
    const marketId = instrumentId;
    const priceDecimals = instrument?.price_decimals ?? 2;
    const previous = selectionRef.current;
    const switched =
      previous === null ||
      previous.exchange !== exchangeId ||
      previous.marketId !== marketId ||
      previous.resolution !== resolution;
    selectionRef.current = { exchange: exchangeId, marketId, resolution };
    if (switched) {
      pendingLive.current = null;
      chartRef.current?.clear();
    }
    const request = ++requestRef.current;
    socketRef.current?.subscribe(exchangeId, marketId, resolution);
    fetchCandles(exchangeId, marketId, resolution)
      .then((candles) => {
        if (request !== requestRef.current) return;
        const bars = candles.flatMap((candle) => {
          const bar = toChartBar(candle);
          return bar ? [bar] : [];
        });
        chartRef.current?.setCandles(bars, priceDecimals);
        const pending = pendingLive.current;
        const lastTime = bars.at(-1)?.time ?? null;
        if (pending && canApplyBar(lastTime, pending.time) && pending.time !== lastTime) {
          chartRef.current?.upsert(pending);
        }
        const latest = candles.at(-1) ?? null;
        setLastCandle((current) => {
          if (!latest) return current;
          if (!current || current.market_id !== marketId || current.resolution !== resolution) {
            return latest;
          }
          return current.open_time_ms >= latest.open_time_ms ? current : latest;
        });
        setCandleError(null);
        setCandlePhase(bars.length === 0 ? "empty" : "ready");
      })
      .catch((error: unknown) => {
        if (request !== requestRef.current) return;
        setCandleError(error instanceof Error ? error.message : "Candle history failed");
        setCandlePhase((phase) => (phase === "ready" ? "ready" : "error"));
      });
  }, [exchangeId, instrumentId, instrument?.price_decimals, resolution, reloadToken]);

  const price = lastCandle?.close ?? instrument?.last_trade_price ?? null;
  const change = instrument?.daily_price_change ?? null;
  const changeValue = change === null ? null : Number(change);

  return (
    <div className="flex h-full min-h-svh flex-col">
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
              onSelect={(next) => {
                pendingLive.current = null;
                chartRef.current?.clear();
                setLastCandle(null);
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
                    pendingLive.current = null;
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
          <p className="text-xs text-muted-foreground uppercase">Last</p>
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
