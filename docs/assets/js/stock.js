(function () {
  const CRITERIA_LABELS = {
    price_above_150_200: "Price above AMA 150 & AMA 200",
    price_above_ma20: "Price above AMA 20",
    ma200_trending_up: "AMA 200 trending up (~1 month)",
    price_above_all_ma: "Price above all four AMAs (20/50/150/200)",
    price_above_ma50: "Price above AMA 50",
    above_52w_low_25pct: "At least 25% above 52-week low",
    within_25pct_52w_high: "Within 25% of 52-week high",
    rs_top_30pct: "Relative strength in top 30% of universe",
  };

  function fmt(value, digits) {
    if (value === null || value === undefined || Number.isNaN(value)) return "—";
    return Number(value).toFixed(digits === undefined ? 2 : digits);
  }

  // Return to the dashboard tab the user came from (e.g. index.html#activity).
  try {
    const ref = new URL(document.referrer);
    if (ref.origin === location.origin && /(\/|index\.html)$/.test(ref.pathname)) {
      document.getElementById("backLink").href = ref.pathname + ref.hash;
    }
  } catch (e) { /* no or foreign referrer: keep the default link */ }

  function fmtRupees(value) {
    if (value === null || value === undefined) return "—";
    if (value >= 1e7) return `Rs ${(value / 1e7).toFixed(2)} Cr`;
    return `Rs ${(value / 1e5).toFixed(1)} L`;
  }

  const params = new URLSearchParams(window.location.search);
  const symbol = params.get("symbol");

  if (!symbol) {
    document.getElementById("stockTitle").textContent = "No symbol specified";
    return;
  }

  const state = { candidates: null, history: null, setup: null };

  const SETUP_LABELS = {
    breakout: "Breakout (volume confirmed)",
    breakout_low_volume: "Breakout (low volume)",
    ready: "VCP ready — within 5% of pivot",
    forming: "VCP forming",
  };

  function renderWarnings(stock) {
    const banner = document.getElementById("warningBanner");
    let html = "";
    if (stock.data_quality && stock.data_quality.possible_corporate_action_gap) {
      html +=
        '<p class="badge warn">Warning: a large single-day price jump was detected — ' +
        "possibly an unadjusted bonus/rights share issuance. Moving averages and 52-week " +
        'range may be distorted. See <a href="DATA_LIMITATIONS.md">data limitations</a>.</p>';
    }
    if (stock.data_quality && stock.data_quality.liquid === false) {
      html +=
        '<p class="badge warn">Illiquid: average daily turnover is below Rs 50 lakh, so this stock ' +
        "is excluded from candidates and setups even if it passes the Trend Template.</p>";
    }
    if (stock.data_quality && !stock.data_quality.sufficient_history) {
      html +=
        '<p class="badge warn">Insufficient history (' + stock.history_days_available +
        " sessions) — Trend Template criteria are not yet evaluable for this stock.</p>";
    }
    banner.innerHTML = html;
  }

  function setupRows() {
    const s = state.setup;
    if (!s) return "";
    const footprint = s.contractions_pct && s.contractions_pct.length
      ? ` · ${s.t_count}T ${s.contractions_pct.map((d) => fmt(d, 1)).join(" → ")}%` : "";
    return `
      <tr><td><strong>Setup</strong></td><td><strong>${SETUP_LABELS[s.status] || s.status}</strong>${footprint}</td></tr>
      <tr><td>Pivot / stop</td><td>${fmt(s.pivot)} / ${fmt(s.stop)} (risk ${fmt(s.risk_pct, 1)}%)</td></tr>`;
  }

  function renderScorecard(stock) {
    const rows = Object.entries(CRITERIA_LABELS).map(([key, label]) => `
      <tr>
        <td>${label}</td>
        <td><span class="badge ${stock.criteria[key] ? "pass" : "fail"}">
          ${stock.criteria[key] ? "pass" : "fail"}</span></td>
      </tr>
    `).join("");
    document.getElementById("scorecardBody").innerHTML = rows + `
      <tr><td><strong>Score</strong></td><td><strong>${stock.score} / 8</strong></td></tr>
      <tr><td>Rank</td><td>#${stock.rank ?? "—"} of ${state.candidates.universe_size}${stock.is_new_candidate ? ' <span class="badge new">new candidate</span>' : ""}</td></tr>
      <tr><td>Avg daily turnover (50d)</td><td>${fmtRupees(stock.avg_daily_turnover)}${stock.data_quality && stock.data_quality.liquid === false ? ' <span class="badge warn">illiquid</span>' : ""}</td></tr>
      ${setupRows()}
      <tr><td>Close</td><td>${fmt(stock.close)}</td></tr>
      <tr><td>AMA 20</td><td>${fmt(stock.ma20)}</td></tr>
      <tr><td>AMA 50</td><td>${fmt(stock.ma50)}</td></tr>
      <tr><td>AMA 150</td><td>${fmt(stock.ma150)}</td></tr>
      <tr><td>AMA 200</td><td>${fmt(stock.ma200)}</td></tr>
      <tr><td>52-week high / low</td><td>${fmt(stock.week52_high)} / ${fmt(stock.week52_low)}</td></tr>
      <tr><td>RS percentile</td><td>${stock.rs_percentile === null ? "—" : fmt(stock.rs_percentile, 0)}</td></tr>
    `;
  }

  // ---- Chart (shared NepseAlpha-style chart in chart.js) ----------------------------

  function renderChart() {
    const view = StockChart.create(
      document.getElementById("priceChart"),
      document.getElementById("chartLegend"),
      state.history,
      { setup: state.setup },
    );
    if (view) document.getElementById("chartReset").addEventListener("click", view.reset);
  }

  function renderAll() {
    const stock = state.candidates.stocks.find((s) => s.symbol === symbol);
    if (!stock) {
      document.getElementById("stockTitle").textContent = `${symbol}: not found in latest run`;
      return;
    }
    document.getElementById("stockTitle").textContent =
      `${stock.symbol} — ${stock.name || ""} (${stock.sector || "n/a"})`;
    renderWarnings(stock);
    renderScorecard(stock);
    if (state.history) renderChart();
  }

  const loadHistory = fetch(`data/history/${encodeURIComponent(symbol)}.json`)
    .then((r) => (r.ok ? r.json() : null))
    .catch(() => null);

  const loadSetups = fetch("data/setups.json")
    .then((r) => (r.ok ? r.json() : null))
    .catch(() => null);

  Promise.all([fetch("data/candidates.json").then((r) => r.json()), loadHistory, loadSetups])
    .then(([candidates, history, setups]) => {
      state.candidates = candidates;
      state.history = history;
      state.setup = setups ? setups.stocks.find((s) => s.symbol === symbol) || null : null;
      if (!history) {
        document.getElementById("chartCard").hidden = true;
        document.getElementById("chartMissing").hidden = false;
      }
      renderAll();
    })
    .catch((err) => {
      document.getElementById("stockTitle").textContent = `${symbol}`;
      document.getElementById("warningBanner").textContent =
        "Data unavailable for this symbol.";
      console.error(err);
    });
})();
