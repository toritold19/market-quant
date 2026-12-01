import { useEffect, useImperativeHandle, useRef, type Ref } from "react";
import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineStyle,
  createChart,
  type HistogramData,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";
import {
  canApplyBar,
  formatCrosshairTime,
  formatUtcTick,
  priceMinMove,
  type ChartBar,
} from "@/features/chart/bars";

export type ChartPriceLine = {
  id: string;
  price: number;
  color: string;
  title: string;
  dashed?: boolean;
};

export type CandleChartHandle = {
  clear: () => void;
  setCandles: (bars: ChartBar[], priceDecimals: number) => void;
  upsert: (bar: ChartBar) => void;
  setOverlays: (lines: ChartPriceLine[]) => void;
};

type CandleChartProps = {
  ref: Ref<CandleChartHandle>;
};

const UP = "#3d9b86";
const DOWN = "#b5524c";

export function CandleChart({ ref }: CandleChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candlesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volumeRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const lastTimeRef = useRef<number | null>(null);
  const readyRef = useRef(false);
  const overlaysRef = useRef<ChartPriceLine[]>([]);
  const priceLinesRef = useRef<IPriceLine[]>([]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const chart = createChart(container, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "#070808" },
        textColor: "#b7b6b0",
        fontFamily: "Geist Variable, sans-serif",
        attributionLogo: true,
      },
      grid: {
        vertLines: { color: "rgba(217, 214, 200, 0.06)" },
        horzLines: { color: "rgba(217, 214, 200, 0.06)" },
      },
      rightPriceScale: { borderColor: "rgba(217, 214, 200, 0.12)" },
      timeScale: {
        borderColor: "rgba(217, 214, 200, 0.12)",
        timeVisible: true,
        secondsVisible: false,
        rightOffset: 6,
        tickMarkFormatter: formatUtcTick,
      },
      localization: { timeFormatter: formatCrosshairTime },
      crosshair: { mode: CrosshairMode.Normal },
    });
    const candles = chart.addSeries(CandlestickSeries, {
      upColor: UP,
      downColor: DOWN,
      borderVisible: false,
      wickUpColor: UP,
      wickDownColor: DOWN,
      priceLineVisible: true,
      lastValueVisible: true,
    });
    const volume = chart.addSeries(HistogramSeries, {
      priceFormat: { type: "volume" },
      priceScaleId: "volume",
      lastValueVisible: false,
      priceLineVisible: false,
    });
    chart.priceScale("volume").applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } });
    chart.priceScale("right").applyOptions({ scaleMargins: { top: 0.06, bottom: 0.24 } });
    chartRef.current = chart;
    candlesRef.current = candles;
    volumeRef.current = volume;
    return () => {
      chart.remove();
      chartRef.current = null;
      candlesRef.current = null;
      volumeRef.current = null;
      readyRef.current = false;
    };
  }, []);

  useImperativeHandle(ref, () => ({
    clear() {
      readyRef.current = false;
      lastTimeRef.current = null;
      removeOverlays();
      candlesRef.current?.setData([]);
      volumeRef.current?.setData([]);
    },
    setCandles(bars, priceDecimals) {
      const candles = candlesRef.current;
      const volume = volumeRef.current;
      const chart = chartRef.current;
      if (!candles || !volume || !chart) return;
      candles.applyOptions({
        priceFormat: {
          type: "price",
          precision: Math.max(0, priceDecimals),
          minMove: priceMinMove(priceDecimals),
        },
      });
      candles.setData(bars.map(toCandle));
      volume.setData(bars.map(toVolume));
      lastTimeRef.current = bars.at(-1)?.time ?? null;
      readyRef.current = true;
      chart.timeScale().fitContent();
      drawOverlays();
    },
    upsert(bar) {
      const candles = candlesRef.current;
      const volume = volumeRef.current;
      if (!candles || !volume || !readyRef.current) return;
      if (!canApplyBar(lastTimeRef.current, bar.time)) return;
      candles.update(toCandle(bar));
      volume.update(toVolume(bar));
      lastTimeRef.current = bar.time;
    },
    setOverlays(lines) {
      overlaysRef.current = lines;
      drawOverlays();
    },
  }), []);

  function removeOverlays() {
    const series = candlesRef.current;
    if (!series) return;
    for (const line of priceLinesRef.current) series.removePriceLine(line);
    priceLinesRef.current = [];
  }

  function drawOverlays() {
    const series = candlesRef.current;
    if (!series || !readyRef.current) return;
    removeOverlays();
    priceLinesRef.current = overlaysRef.current.flatMap((line) => {
      if (!Number.isFinite(line.price)) return [];
      return [
        series.createPriceLine({
          price: line.price,
          color: line.color,
          lineWidth: 1,
          lineStyle: line.dashed ? LineStyle.Dashed : LineStyle.Solid,
          axisLabelVisible: true,
          title: line.title,
        }),
      ];
    });
  }

  return (
    <div
      ref={containerRef}
      className="h-full min-h-[28rem] w-full"
      role="img"
      aria-label="Candlestick chart with volume"
    />
  );
}

function toCandle(bar: ChartBar) {
  return {
    time: bar.time,
    open: bar.open,
    high: bar.high,
    low: bar.low,
    close: bar.close,
  };
}

function toVolume(bar: ChartBar): HistogramData<UTCTimestamp> {
  return {
    time: bar.time,
    value: bar.volume,
    color: bar.close >= bar.open ? "rgba(61, 155, 134, 0.45)" : "rgba(181, 82, 76, 0.5)",
  };
}
