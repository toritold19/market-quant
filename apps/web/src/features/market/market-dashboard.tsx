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
import { ActivityTimeline, TerminalRail } from "@/features/market/terminal-rail";
import { createMarketSession } from "@/features/market/market-session";
import { priceSourceLabel, selectDisplayedPrice } from "@/features/market/price";
import {
  browserTimeZone,
  buildActivityEvents,
  overlayLines,
  sessionBands,
  type ActivityEvent,
  type CrossingMemory,
  type OverlayId,
} from "@/features/market/session-levels";
import { OverlayBar, OverviewStrip, SessionBoard } from "@/features/market/workspace";
import { fetchCandles, fetchExchanges, fetchInitialPreference, fetchInstruments, fetchSessions } from "@/services/market";
import { openMarketSocket, type MarketSocket } from "@/services/market-socket";
import type {
  Candle,
  ExchangeInfo,
  FeedStatus,
  Instrument,
  MarketFlow,
  OrderBookState,
  SessionSnapshot,
} from "@/types/market";

type WorkspaceView = "mercado" | "flujo" | "sesiones" | "eventos";

const RESOLUTION_MS: Record<string, number> = {
  "1m": 60_000,
  "5m": 300_000,
  "15m": 900_000,
  "30m": 1_800_000,
  "1h": 3_600_000,
  "4h": 14_400_000,
  "12h": 43_200_000,
  "1d": 86_400_000,
};

const FLOW_SOURCES = new Set(["operaciones ejecutadas", "barridos", "absorción"]);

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
  const [candleConfirmed, setCandleConfirmed] = useState(false);
  const [railOpen, setRailOpen] = useState(false);
  const [orderBook, setOrderBook] = useState<OrderBookState | null>(null);
  const [marketFlow, setMarketFlow] = useState<MarketFlow | null>(null);
  const [view, setView] = useState<WorkspaceView>("mercado");
  const [sessions, setSessions] = useState<SessionSnapshot | null>(null);
  const [overlays, setOverlays] = useState<OverlayId[]>([]);
  const [displayZone, setDisplayZone] = useState(browserTimeZone);
  const [events, setEvents] = useState<ActivityEvent[]>([]);

  const chartRef = useRef<CandleChartHandle>(null);
  const socketRef = useRef<MarketSocket | null>(null);
  // Owned by the socket effect below. A session created during render stays
  // disposed after StrictMode replays that effect's cleanup, and history is dropped.
  const sessionRef = useRef<ReturnType<typeof createMarketSession> | null>(null);
  const instrumentIdRef = useRef<number | null>(instrumentId);
  const exchangeRef = useRef(exchangeId);
  const resolutionRef = useRef(resolution);
  const reloadRef = useRef<() => void>(() => {});
  const crossingRef = useRef<CrossingMemory | null>(null);

  const exchange = exchanges.find((item) => item.id === exchangeId) ?? null;
  const instrument =
    instruments.find((item) => item.exchange === exchangeId && item.market_id === instrumentId) ??
    null;
  const resolutions = exchange?.resolutions ?? [];

  useEffect(() => {
    const session = createMarketSession();
    sessionRef.current = session;
    const socket = openMarketSocket({
      onStatus: (status) => {
        setFeed(status);
        if (status.connection !== "connected") setCandleConfirmed(false);
      },
      onSubscribed: (channel) => {
        if (
          channel.exchange === exchangeRef.current &&
          channel.marketId === instrumentIdRef.current &&
          channel.resolution === resolutionRef.current
        ) {
          setCandleConfirmed(true);
        }
      },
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
    Promise.all([fetchExchanges(), fetchInstruments(exchangeId), fetchInitialPreference()])
      .then(([nextExchanges, nextInstruments, preference]) => {
        if (cancelled) return;
        const owned = nextInstruments.filter((item) => item.exchange === exchangeId);
        setExchanges(nextExchanges);
        setInstruments(owned);
        const currentInstrumentId = instrumentIdRef.current;
        const nextInstrumentId =
          currentInstrumentId !== null &&
          owned.some((item) => item.market_id === currentInstrumentId)
            ? currentInstrumentId
            : chooseInitialInstrument(owned, preference)?.market_id ?? null;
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

  useEffect(() => {
    if (instrumentId === null) return;
    let cancelled = false;
    const marketId = instrumentId;
    const load = () => {
      fetchSessions(exchangeId, marketId).then((snapshot) => {
        if (!cancelled) setSessions(snapshot);
      });
    };
    load();
    const timer = window.setInterval(load, 30_000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [exchangeId, instrumentId, reloadToken]);

  useEffect(() => {
    const current =
      sessions && sessions.exchange === exchangeId && sessions.market_id === instrumentId ? sessions : null;
    chartRef.current?.setOverlays?.(overlayLines(current, overlays));
    const step = RESOLUTION_MS[resolution] ?? 60_000;
    const now = Date.now();
    chartRef.current?.setSessionBands?.(
      sessionBands(current?.session_profile?.windows ?? [], now - step * 520, now + step * 30),
    );
  }, [sessions, overlays, exchangeId, instrumentId, resolution]);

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

  const selectedBook =
    orderBook !== null && orderBook.exchange === exchangeId && orderBook.market_id === instrumentId
      ? orderBook
      : null;
  const bookChip = bookChipLabel(selectedBook?.status);
  const tradeChip = tradeChipLabel(flowForSelection?.feed_status);

  const sessionView =
    sessions && sessions.exchange === exchangeId && sessions.market_id === instrumentId ? sessions : null;
  const zones = [...new Set([displayZone, "UTC", ...(sessionView?.occurrences.map((item) => item.timezone) ?? [])])];
  const showChart = view === "mercado" || view === "sesiones";
  const flowEvents = events.filter((event) => FLOW_SOURCES.has(event.source));

  useEffect(() => {
    const next = buildActivityEvents({
      flow: flowForSelection,
      sessions: sessionView,
      price,
      priceSource: priceSourceLabel(displayed.source),
      instrumentKey: `${exchangeId}:${instrumentId ?? "none"}`,
      nowMs: Date.now(),
      memory: crossingRef.current,
    });
    crossingRef.current = next.memory;
    setEvents(next.events);
  }, [marketFlow, sessions, price, displayed.source, exchangeId, instrumentId, flowForSelection, sessionView]);

  return (
    <div className="flex h-full min-h-0 flex-col overflow-x-hidden overflow-y-auto bg-[#070808] text-[#d9d6c8]">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 px-3 py-2">
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          <h1 className="text-sm font-medium tracking-tight">Market Quant</h1>
          <nav className="flex flex-wrap gap-1" aria-label="Secciones">
            {(
              [
                ["mercado", "Mercado"],
                ["flujo", "Flujo"],
                ["sesiones", "Sesiones"],
                ["eventos", "Eventos"],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                aria-pressed={view === id}
                className={`px-1.5 py-0.5 text-[11px] tracking-wide uppercase ${view === id ? "text-[#d9d6c8]" : "text-[#8a8880]"}`}
                onClick={() => setView(id)}
              >
                {label}
              </button>
            ))}
            <button type="button" disabled className="px-1.5 py-0.5 text-[11px] tracking-wide text-[#5c5b56] uppercase">
              AI Arena
            </button>
          </nav>
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-1">
          <ConnectionStatus status={feed} />
          <FeedChip label="velas" value={candleConfirmed ? "confirmado" : "sin confirmar"} />
          <FeedChip label="libro" value={bookChip} />
          <FeedChip label="trades" value={tradeChip} />
        </div>
      </header>

      <section className="grid gap-3 border-b border-white/10 px-3 py-2 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end">
        <div className="grid min-w-0 gap-2 sm:grid-cols-[8rem_minmax(0,16rem)_minmax(0,1fr)] sm:items-end">
          <label className="grid gap-1 text-[11px] text-[#8a8880]">
            Exchange
            <select
              aria-label="Exchange"
              className="h-7 border border-white/10 bg-[#070808] px-2 text-xs text-[#d9d6c8]"
              value={exchangeId}
              disabled={catalogPhase === "loading"}
              onChange={(event) => {
                setCatalogPhase("loading");
                setCatalogError(null);
                setMarketFlow(null);
                setOrderBook(null);
                setSessions(null);
                setCandleConfirmed(false);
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
          <div className="grid min-w-0 gap-1 text-[11px] text-[#8a8880]">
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
                setCandleConfirmed(false);
                setCandlePhase("loading");
                setSessions(null);
                setInstrumentId(next.market_id);
              }}
            />
          </div>
          <div className="grid min-w-0 gap-1 text-[11px] text-[#8a8880]">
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
                    setCandleConfirmed(false);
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

        <div className="min-w-0 sm:min-w-44">
          <p className="text-[11px] text-[#8a8880] uppercase">
            {priceSourceLabel(displayed.source)}
            {tradeIsStale && displayed.source === "last_trade" ? " · stale" : ""}
          </p>
          <p className="font-mono text-2xl leading-none tabular-nums">
            {price && instrument ? formatPrice(price, instrument.price_decimals) : "—"}
          </p>
          <p className="mt-1 text-xs text-[#8a8880]">
            {instrument
              ? `${instrument.symbol} · ${kindLabel(instrument.kind)} · market ${instrument.market_id}`
              : "Waiting for an instrument"}
          </p>
          {change !== null && changeValue !== null && Number.isFinite(changeValue) ? (
            <p className={changeValue >= 0 ? "text-sm text-[#3d9b86]" : "text-sm text-[#b5524c]"}>
              {formatPercent(change)} 24h
            </p>
          ) : null}
          {lastCandle ? (
            <p className="text-xs text-muted-foreground">{formatUtcStamp(lastCandle.open_time)}</p>
          ) : null}
        </div>
      </section>

      {view === "mercado" ? (
        <OverviewStrip
          snapshot={sessionView}
          priceDecimals={instrument?.price_decimals ?? 2}
          dailyChange={change}
          displayZone={displayZone}
          zones={zones}
          onZone={setDisplayZone}
        />
      ) : null}
      {view === "mercado" || view === "sesiones" ? (
        <SessionBoard
          snapshot={sessionView}
          priceDecimals={instrument?.price_decimals ?? 2}
          sizeDecimals={instrument?.size_decimals ?? 4}
          displayZone={displayZone}
          expanded={view === "sesiones"}
        />
      ) : null}

      <section
        hidden={!showChart}
        className={`grid min-h-0 flex-1 ${view === "mercado" ? "lg:grid-cols-[minmax(0,1fr)_18rem]" : ""}`}
      >
        <div className="relative min-h-[24rem] min-w-0 lg:min-h-[28rem]" data-chart-slot="price volume">
        <CandleChart ref={chartRef} />
        <div className="absolute top-2 left-2 z-10 max-w-[75%]">
          <OverlayBar
            enabled={overlays}
            onToggle={(id) =>
              setOverlays((current) =>
                current.includes(id) ? current.filter((item) => item !== id) : [...current, id],
              )
            }
          />
        </div>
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
        </div>
        {view === "mercado" ? (
          <aside className="min-w-0 border-white/10 xl:border-l">
            <button
              type="button"
              className="w-full border-b border-white/10 px-2 py-1 text-left text-[11px] tracking-wide text-[#8a8880] uppercase lg:hidden"
              onClick={() => setRailOpen((open) => !open)}
            >
              {railOpen ? "Ocultar libro" : "Libro"}
            </button>
            <div className={railOpen ? "block" : "hidden lg:block"}>
              <TerminalRail
                book={selectedBook}
                flow={flowForSelection}
                priceDecimals={instrument?.price_decimals ?? 2}
                sizeDecimals={instrument?.size_decimals ?? 8}
                layout="book"
              />
            </div>
          </aside>
        ) : null}
      </section>
      {view === "flujo" ? (
        <section className="grid min-h-0 flex-1 lg:grid-cols-[minmax(0,1fr)_20rem]">
          <div className="min-w-0">
            <MarketFlowPanel
              flow={flowForSelection}
              priceDecimals={instrument?.price_decimals ?? 2}
              expanded
            />
            <ActivityTimeline events={flowEvents} mode="details" />
          </div>
          <TerminalRail
            book={selectedBook}
            flow={flowForSelection}
            priceDecimals={instrument?.price_decimals ?? 2}
            sizeDecimals={instrument?.size_decimals ?? 8}
            layout="both"
          />
        </section>
      ) : null}
      {view === "eventos" ? <ActivityTimeline events={events} mode="full" /> : null}
      <Attribution />
    </div>
  );
}

function FeedChip({ label, value }: { label: string; value: string }) {
  return (
    <span className="border border-white/10 px-1.5 py-0.5 text-[10px] tracking-wide text-[#b7b6b0] uppercase">
      {label} · {value}
    </span>
  );
}

function bookChipLabel(status: string | undefined): string {
  if (status === "live") return "confirmado";
  if (status === "syncing" || status === "resyncing") return "sincronizando";
  if (status === "invalid") return "inválido";
  if (status === "disconnected") return "desconectado";
  return "sin datos";
}

function tradeChipLabel(status: string | undefined): string {
  if (status === "live") return "confirmado";
  if (status === "stale") return "desactualizado";
  if (status === "invalid") return "inválido";
  if (status === "unavailable") return "sin datos";
  return "sin confirmar";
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
