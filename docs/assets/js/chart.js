// Shared NepseAlpha-style price chart (TradingView Lightweight Charts): daily candles,
// volume pane, AMA 20/50/150/200 and optional pivot/stop lines. Used by the stock page and
// by the inline quick-view on the dashboard.
(function () {
  const UP = "#26a69a";
  const DOWN = "#ef5350";
  // Same colors NepseAlpha uses for these four "Moving Average Adaptive" lines.
  const MA_PERIODS = [20, 50, 150, 200];
  const MA_COLORS = { 20: "#ec407a", 50: "#ffa726", 150: "#26c6da", 200: "#ab47bc" };

  function fmt(value, digits) {
    if (value === null || value === undefined || Number.isNaN(value)) return "—";
    return Number(value).toFixed(digits === undefined ? 2 : digits);
  }

  function fmtVolume(v) {
    if (v === null || v === undefined) return "—";
    if (v >= 1e6) return (v / 1e6).toFixed(2) + "M";
    if (v >= 1e3) return (v / 1e3).toFixed(2) + "K";
    return String(Math.round(v));
  }

  function cssVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function themeOptions() {
    const border = cssVar("--border");
    return {
      layout: { background: { type: "solid", color: cssVar("--bg") }, textColor: cssVar("--muted"), fontSize: 12 },
      grid: { vertLines: { color: border }, horzLines: { color: border } },
      rightPriceScale: { borderColor: border },
      timeScale: { borderColor: border },
    };
  }

  function buildBars(series) {
    // Older history files only carried `close`; fall back to a flat bar so they still draw.
    return series.map((p) => ({
      time: p.date,
      open: p.open ?? p.close,
      high: p.high ?? p.close,
      low: p.low ?? p.close,
      close: p.close,
      volume: p.volume ?? null,
    })).filter((b) => b.close !== null && b.close !== undefined);
  }

  function legendHtml(bar, prev, point, adjustment) {
    const change = prev ? (bar.close / prev.close - 1) * 100 : null;
    const color = bar.close >= bar.open ? UP : DOWN;
    const amas = MA_PERIODS.map((p) => `
      <span class="lg-item"><span class="lg-dot" style="background:${MA_COLORS[p]}"></span>AMA ${p}
        <b style="color:${MA_COLORS[p]}">${fmt(point[`ama${p}`])}</b></span>`).join("");
    return `
      <div class="lg-row">
        <span class="lg-date">${bar.time}</span>
        <span>O <b style="color:${color}">${fmt(bar.open)}</b></span>
        <span>H <b style="color:${color}">${fmt(bar.high)}</b></span>
        <span>L <b style="color:${color}">${fmt(bar.low)}</b></span>
        <span>C <b style="color:${color}">${fmt(bar.close)}</b></span>
        ${change === null ? "" : `<b style="color:${change >= 0 ? UP : DOWN}">${change >= 0 ? "+" : ""}${fmt(change)}%</b>`}
        <span>Vol <b>${fmtVolume(bar.volume)}</b></span>
      </div>
      <div class="lg-row">${amas}</div>
      ${adjustment ? `<div class="lg-row"><span>Ex-date: <b>${adjustment}</b> — earlier prices adjusted</span></div>` : ""}`;
  }

  /**
   * Draw `history` ({series: [{date, open, high, low, close, volume, ama20..ama200}],
   * adjustments: [{date, label}]}, prices already adjusted for bonus/rights) into
   * `container`, with the OHLC/AMA readout in `legend`. Returns {reset, destroy}, or null
   * when there is nothing to draw.
   */
  function create(container, legend, history, options) {
    const opts = { setup: null, initialBars: 130, ...options };
    const bars = buildBars(history.series || []);
    if (!bars.length) {
      container.textContent = "No price history available for this symbol.";
      return null;
    }
    const pointByDate = new Map(history.series.map((p) => [p.date, p]));
    const indexByTime = new Map(bars.map((b, i) => [b.time, i]));

    const chart = LightweightCharts.createChart(container, {
      autoSize: true,
      ...themeOptions(),
      crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
      timeScale: { ...themeOptions().timeScale, rightOffset: 4 },
      localization: { priceFormatter: (p) => p.toFixed(2) },
    });

    const candles = chart.addCandlestickSeries({
      upColor: UP, downColor: DOWN, wickUpColor: UP, wickDownColor: DOWN, borderVisible: false,
      priceLineVisible: false,
    });
    candles.priceScale().applyOptions({ scaleMargins: { top: 0.14, bottom: 0.24 } });
    candles.setData(bars.map(({ time, open, high, low, close }) => ({ time, open, high, low, close })));
    // "A" under the candle on each bonus/rights ex-date; the legend spells it out on hover.
    const adjustments = (history.adjustments || []).filter((a) => indexByTime.has(a.date));
    const adjustmentByDate = new Map();
    adjustments.forEach((a) => {
      const earlier = adjustmentByDate.get(a.date);
      adjustmentByDate.set(a.date, earlier ? `${earlier}, ${a.label}` : a.label);
    });
    candles.setMarkers([...adjustmentByDate.keys()].sort().map((time) => ({
      time, position: "belowBar", shape: "circle", color: "#42a5f5", text: "A",
    })));
    if (opts.setup) {
      candles.createPriceLine({ price: opts.setup.pivot, color: "#42a5f5", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "Pivot" });
      candles.createPriceLine({ price: opts.setup.stop, color: DOWN, lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "Stop" });
    }

    if (bars.some((b) => b.volume !== null)) {
      const volume = chart.addHistogramSeries({
        priceScaleId: "",
        priceFormat: { type: "volume" },
        priceLineVisible: false,
        lastValueVisible: false,
      });
      volume.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
      volume.setData(bars.map((b) => ({
        time: b.time,
        value: b.volume ?? 0,
        color: (b.close >= b.open ? UP : DOWN) + "80",
      })));
    }

    MA_PERIODS.forEach((period) => {
      const line = chart.addLineSeries({
        color: MA_COLORS[period],
        lineWidth: 2,
        priceLineVisible: false,
        crosshairMarkerVisible: false,
      });
      line.setData(history.series
        .filter((p) => indexByTime.has(p.date))
        .map((p) => {
          const v = p[`ama${period}`];
          return v === null || v === undefined ? { time: p.date } : { time: p.date, value: v };
        }));
    });

    const last = bars.length - 1;
    const renderLegend = (idx) => {
      const bar = bars[idx];
      legend.innerHTML = bar ? legendHtml(bar, bars[idx - 1], pointByDate.get(bar.time) || {}, adjustmentByDate.get(bar.time)) : "";
    };
    const reset = () => {
      chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, last - opts.initialBars), to: last + 4 });
      chart.priceScale("right").applyOptions({ autoScale: true });
    };
    reset();
    renderLegend(last);
    chart.subscribeCrosshairMove((param) => {
      const idx = param.time !== undefined ? indexByTime.get(param.time) : undefined;
      renderLegend(idx === undefined ? last : idx);
    });

    const scheme = window.matchMedia("(prefers-color-scheme: dark)");
    const retheme = () => chart.applyOptions(themeOptions());
    if (scheme.addEventListener) scheme.addEventListener("change", retheme);

    return {
      reset,
      destroy() {
        if (scheme.removeEventListener) scheme.removeEventListener("change", retheme);
        chart.remove();
      },
    };
  }

  window.StockChart = { create };
})();
