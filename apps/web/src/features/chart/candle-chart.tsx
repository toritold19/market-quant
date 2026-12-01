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
  type IPrimitivePaneRenderer,
  type IPrimitivePaneView,
  type ISeriesApi,
  type ISeriesPrimitive,
  type SeriesAttachedParameter,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import {
  canApplyBar,
  formatCrosshairTime,
  formatUtcTick,
  priceMinMove,
  type ChartBar,
} from "@/features/chart/bars";
import type { ChartSessionBand } from "@/features/market/session-levels";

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
  setSessionBands: (bands: ChartSessionBand[]) => void;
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
  const bandsPrimitiveRef = useRef<SessionBandsPrimitive | null>(null);
  const barTimesRef = useRef<number[]>([]);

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
    chart.priceScale("right").applyOptions({ scaleMargins: { top: 0.08, bottom: 0.24 } });
    const bands = new SessionBandsPrimitive();
    candles.attachPrimitive(bands);
    bandsPrimitiveRef.current = bands;
    chartRef.current = chart;
    candlesRef.current = candles;
    volumeRef.current = volume;
    return () => {
      chart.remove();
      chartRef.current = null;
      candlesRef.current = null;
      volumeRef.current = null;
      bandsPrimitiveRef.current = null;
      readyRef.current = false;
    };
  }, []);

  useImperativeHandle(ref, () => ({
    clear() {
      readyRef.current = false;
      lastTimeRef.current = null;
      barTimesRef.current = [];
      removeOverlays();
      bandsPrimitiveRef.current?.update([], []);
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
      barTimesRef.current = bars.map((bar) => bar.time);
      lastTimeRef.current = bars.at(-1)?.time ?? null;
      readyRef.current = true;
      chart.timeScale().fitContent();
      drawOverlays();
      bandsPrimitiveRef.current?.update(bandsPrimitiveRef.current.bands, barTimesRef.current);
    },
    upsert(bar) {
      const candles = candlesRef.current;
      const volume = volumeRef.current;
      if (!candles || !volume || !readyRef.current) return;
      if (!canApplyBar(lastTimeRef.current, bar.time)) return;
      candles.update(toCandle(bar));
      volume.update(toVolume(bar));
      const times = barTimesRef.current;
      if (times.length === 0 || bar.time > times[times.length - 1]!) times.push(bar.time);
      else if (bar.time === times[times.length - 1]) times[times.length - 1] = bar.time;
      lastTimeRef.current = bar.time;
      bandsPrimitiveRef.current?.update(bandsPrimitiveRef.current.bands, times);
    },
    setOverlays(lines) {
      overlaysRef.current = lines;
      drawOverlays();
    },
    setSessionBands(bands) {
      bandsPrimitiveRef.current?.update(bands, barTimesRef.current);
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

class SessionBandsPrimitive implements ISeriesPrimitive<Time> {
  bands: ChartSessionBand[] = [];
  private times: number[] = [];
  private requestUpdate: () => void = () => {};
  private chart: IChartApi | null = null;
  private readonly views: readonly IPrimitivePaneView[];

  constructor() {
    this.views = [new SessionBandPaneView(this)];
  }

  attached(param: SeriesAttachedParameter<Time>) {
    this.chart = param.chart;
    this.requestUpdate = param.requestUpdate;
  }

  detached() {
    this.chart = null;
    this.requestUpdate = () => {};
  }

  paneViews() {
    return this.views;
  }

  update(bands: ChartSessionBand[], times: number[]) {
    this.bands = bands;
    this.times = times;
    this.requestUpdate();
  }

  timeToX(target: number): number | null {
    const chart = this.chart;
    const times = this.times;
    if (!chart || times.length < 2) return null;
    const scale = chart.timeScale();
    const xAt = (time: number) => scale.timeToCoordinate(time as UTCTimestamp);
    const first = times[0]!;
    const last = times[times.length - 1]!;
    let left = first;
    let right = times[1]!;
    if (target > first && target < last) {
      let lo = 0;
      let hi = times.length - 1;
      while (lo + 1 < hi) {
        const mid = (lo + hi) >> 1;
        if (times[mid]! <= target) lo = mid;
        else hi = mid;
      }
      left = times[lo]!;
      right = times[hi]!;
    } else if (target >= last) {
      left = times[times.length - 2]!;
      right = last;
    }
    const x0 = xAt(left);
    const x1 = xAt(right);
    if (x0 === null || x1 === null || right === left) return x0;
    return x0 + ((target - left) / (right - left)) * (x1 - x0);
  }
}

type BandMedia = {
  context: CanvasRenderingContext2D;
  mediaSize: { width: number; height: number };
};

type BandCanvas = {
  useMediaCoordinateSpace: (draw: (scope: BandMedia) => void) => void;
};

class SessionBandPaneView implements IPrimitivePaneView {
  private readonly primitive: SessionBandsPrimitive;

  constructor(primitive: SessionBandsPrimitive) {
    this.primitive = primitive;
  }

  zOrder() {
    return "bottom" as const;
  }

  renderer(): IPrimitivePaneRenderer {
    return {
      draw: (target) => {
        this.paint(target as BandCanvas);
      },
    };
  }

  private paint(target: BandCanvas) {
    const bands = this.primitive.bands;
    if (bands.length === 0) return;
    target.useMediaCoordinateSpace(({ context, mediaSize }: BandMedia) => {
      for (const band of bands) {
        const start = this.primitive.timeToX(band.startSec);
        const end = this.primitive.timeToX(band.endSec);
        if (start === null || end === null) continue;
        const left = Math.min(start, end);
        const right = Math.max(start, end);
        if (right < 0 || left > mediaSize.width) continue;
        const x = Math.max(0, left);
        const width = Math.min(mediaSize.width, right) - x;
        if (width < 1) continue;
        context.save();
        context.beginPath();
        context.rect(x, 0, width, mediaSize.height);
        context.clip();
        context.fillStyle = band.color;
        context.fillRect(x, 0, width, mediaSize.height);
        if (width >= 42) {
          context.fillStyle = band.labelColor;
          context.font = "12px Geist Variable, sans-serif";
          context.textBaseline = "top";
          const labelWidth = context.measureText(band.name).width;
          if (width >= labelWidth + 12) {
            const labelX = x + Math.max(6, (width - labelWidth) / 2);
            context.fillText(band.name, Math.min(labelX, x + width - labelWidth - 4), 28);
          }
        }
        context.restore();
      }
    });
  }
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
