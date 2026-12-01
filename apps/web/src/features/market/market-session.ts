import { canApplyBar, toChartBar, type ChartBar } from "@/features/chart/bars";
import type { Candle } from "@/types/market";

export type SessionSelection = {
  exchange: string;
  marketId: number;
  resolution: string;
};

export type MarketSession = {
  select: (next: SessionSelection) => { requestId: number; switched: boolean };
  clear: () => void;
  isCurrent: (requestId: number) => boolean;
  acceptCandle: (candle: Candle) => ChartBar | null;
  pendingBar: (lastHistoryTime: number | null) => ChartBar | null;
  dispose: () => void;
};

export function createMarketSession(): MarketSession {
  let selection: SessionSelection | null = null;
  let requestId = 0;
  let pending: ChartBar | null = null;
  let disposed = false;

  return {
    select(next) {
      const switched = !sameSelection(selection, next);
      selection = next;
      if (switched) pending = null;
      requestId += 1;
      return { requestId, switched };
    },
    clear() {
      selection = null;
      pending = null;
      requestId += 1;
    },
    isCurrent(id) {
      return !disposed && id === requestId;
    },
    acceptCandle(candle) {
      if (disposed || !selection || !matchesSelection(candle, selection)) return null;
      const bar = toChartBar(candle);
      if (!bar) return null;
      pending = bar;
      return bar;
    },
    pendingBar(lastHistoryTime) {
      if (!pending || !canApplyBar(lastHistoryTime, pending.time)) return null;
      return pending;
    },
    dispose() {
      disposed = true;
      selection = null;
      pending = null;
      requestId += 1;
    },
  };
}

function sameSelection(left: SessionSelection | null, right: SessionSelection): boolean {
  return (
    left !== null &&
    left.exchange === right.exchange &&
    left.marketId === right.marketId &&
    left.resolution === right.resolution
  );
}

function matchesSelection(candle: Candle, selection: SessionSelection): boolean {
  return (
    candle.exchange === selection.exchange &&
    candle.market_id === selection.marketId &&
    candle.resolution === selection.resolution
  );
}
