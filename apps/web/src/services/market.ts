import { fetchJson } from "@/services/api";
import type { Candle, ExchangeInfo, Instrument } from "@/types/market";

export function fetchExchanges(): Promise<ExchangeInfo[]> {
  return fetchJson<ExchangeInfo[]>("/api/exchanges");
}

export function fetchInstruments(exchange: string): Promise<Instrument[]> {
  const params = new URLSearchParams({ exchange, status: "active" });
  return fetchJson<Instrument[]>(`/api/instruments?${params.toString()}`);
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
