import { fetchJson } from "@/services/api";
import type {
  Candle,
  ExchangeInfo,
  Instrument,
  InstrumentPreference,
  SessionSnapshot,
} from "@/types/market";

export function fetchExchanges(): Promise<ExchangeInfo[]> {
  return fetchJson<ExchangeInfo[]>("/api/exchanges");
}

export function fetchInstruments(exchange: string): Promise<Instrument[]> {
  const params = new URLSearchParams({ exchange, status: "active" });
  return fetchJson<Instrument[]>(`/api/instruments?${params.toString()}`);
}

export async function fetchInitialPreference(): Promise<InstrumentPreference | null> {
  try {
    const body = await fetchJson<unknown>("/api/preferences");
    if (!body || typeof body !== "object") return null;
    const exchange = (body as { exchange?: unknown }).exchange;
    const symbol = (body as { symbol?: unknown }).symbol;
    if (typeof exchange !== "string" || typeof symbol !== "string") return null;
    if (!exchange || !symbol) return null;
    return { exchange, symbol };
  } catch {
    return null;
  }
}

export async function fetchSessions(
  exchange: string,
  marketId: number,
): Promise<SessionSnapshot | null> {
  try {
    const params = new URLSearchParams({ exchange, market_id: String(marketId) });
    const body = await fetchJson<unknown>(`/api/sessions?${params.toString()}`);
    if (!body || typeof body !== "object" || Array.isArray(body)) return null;
    const snapshot = body as Partial<SessionSnapshot>;
    if (snapshot.exchange !== exchange || snapshot.market_id !== marketId) return null;
    if (!Array.isArray(snapshot.occurrences)) return null;
    return snapshot as SessionSnapshot;
  } catch {
    return null;
  }
}

export function fetchCandles(
  exchange: string,
  marketId: number,
  resolution: string,
): Promise<Candle[]> {
  const params = new URLSearchParams({
    exchange,
    market_id: String(marketId),
    resolution,
  });
  return fetchJson<Candle[]>(`/api/candles?${params.toString()}`);
}
