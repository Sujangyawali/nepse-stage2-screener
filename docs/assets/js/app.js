(function () {
  // Columns that read naturally ascending on first click; everything else starts descending.
  const ASCENDING_FIRST = new Set([
    "rank", "order", "symbol", "sector", "pct_from_52w_high", "screener_rank",
    "status_order", "dist_to_pivot_pct", "tightness_pct", "volume_dry_up_ratio", "stop",
  ]);

  const SETUP_STATUS = {
    breakout: { label: "Breakout", cls: "pass", title: "Closed above the pivot on strong volume" },
    breakout_low_volume: { label: "Breakout · low vol", cls: "warn", title: "Closed above the pivot, but volume < 1.5x average" },
    ready: { label: "Ready", cls: "ready", title: "Valid VCP within 5% below the pivot" },
    forming: { label: "Forming", cls: "neutral", title: "Valid VCP, more than 5% below the pivot" },
  };
  const SETUP_STATUS_ORDER = ["breakout", "breakout_low_volume", "ready", "forming"];
  const CRITERIA_SHORT = {
    price_above_150_200: "price > AMA 150/200",
    price_above_ma20: "price > AMA 20",
    ma200_trending_up: "AMA 200 rising",
    price_above_all_ma: "price > all AMAs",
    price_above_ma50: "price > AMA 50",
    above_52w_low_25pct: "25% above 52w low",
    within_25pct_52w_high: "within 25% of 52w high",
    rs_top_30pct: "RS top 30%",
    illiquid: "illiquid (avg turnover < Rs 50 lakh/day)",
  };

  const CATEGORY_LABELS = { volume: "Vol", transactions: "Txn", turnover: "T/O" };
  const CATEGORY_TITLES = { volume: "Top 10 by volume", transactions: "Top 10 by transactions", turnover: "Top 10 by turnover" };

  function fmt(value, digits) {
    if (value === null || value === undefined || Number.isNaN(value)) return "—";
    return Number(value).toFixed(digits === undefined ? 2 : digits);
  }

  function fmtInt(value) {
    if (value === null || value === undefined) return "—";
    return Math.round(value).toLocaleString("en-IN");
  }

  // NEPSE convention: turnover in crore (1 Cr = 10,000,000) or lakh (1 L = 100,000) rupees.
  function fmtRupees(value) {
    if (value === null || value === undefined) return "—";
    if (value >= 1e7) return `Rs ${(value / 1e7).toFixed(2)} Cr`;
    if (value >= 1e5) return `Rs ${(value / 1e5).toFixed(2)} L`;
    return `Rs ${fmtInt(value)}`;
  }

  function badge(pass, warn) {
    const cls = warn ? "warn" : pass ? "pass" : "fail";
    const label = warn ? "warn" : pass ? "yes" : "no";
    return `<span class="badge ${cls}">${label}</span>`;
  }

  function sortRows(rows, key, dir) {
    return rows.slice().sort((a, b) => {
      const av = a[key];
      const bv = b[key];
      if (av === null || av === undefined) return 1;
      if (bv === null || bv === undefined) return -1;
      if (av < bv) return -1 * dir;
      if (av > bv) return 1 * dir;
      return 0;
    });
  }

  function stockPageUrl(symbol) {
    return `stock.html?symbol=${encodeURIComponent(symbol)}`;
  }

  // ---- Inline chart quick-view ------------------------------------------------------
  // Clicking a row whose symbol has a published chart opens the chart in a row right
  // below it (one at a time); other rows go to the stock page as before.

  const preview = { chartSymbols: null, body: null, symbol: null, view: null, histories: new Map() };

  function loadHistory(symbol) {
    if (!preview.histories.has(symbol)) {
      preview.histories.set(symbol, fetch(`data/history/${encodeURIComponent(symbol)}.json`)
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null));
    }
    return preview.histories.get(symbol);
  }

  function closePreview() {
    if (preview.view) preview.view.destroy();
    document.querySelectorAll("tr.preview-row").forEach((tr) => tr.remove());
    document.querySelectorAll("tr.previewing").forEach((tr) => tr.classList.remove("previewing"));
    preview.view = preview.body = preview.symbol = null;
  }

  function previewSummary(symbol) {
    const stock = screener.data && screener.data.stocks.find((s) => s.symbol === symbol);
    const setup = setups.rows.find((s) => s.symbol === symbol);
    const parts = [];
    if (stock) {
      parts.push(`#${stock.rank ?? "—"} · ${stock.score}/8`);
      if (stock.rs_percentile !== null) parts.push(`RS ${fmt(stock.rs_percentile, 0)}`);
      parts.push(`${fmt(stock.pct_from_52w_high, 1)}% from 52w high`);
    }
    let html = parts.map((p) => `<span>${p}</span>`).join("");
    if (stock && stock.is_candidate) html += `<span class="badge pass">Stage 2</span>`;
    if (setup) {
      const st = SETUP_STATUS[setup.status];
      html += `<span class="badge ${st.cls}">${st.label}</span><span>Pivot ${fmt(setup.pivot)} · Stop ${fmt(setup.stop)}</span>`;
    }
    return { stock, setup, html };
  }

  function sizePreview() {
    // Keep the chart the width of the visible table area, even when the table scrolls sideways.
    document.querySelectorAll(".preview").forEach((el) => {
      el.style.width = `${el.closest(".table-wrap").clientWidth}px`;
    });
  }

  function openPreview(row, body) {
    closePreview();
    const symbol = row.dataset.symbol;
    const { stock, setup, html } = previewSummary(symbol);
    const tr = document.createElement("tr");
    tr.className = "preview-row";
    tr.innerHTML = `
      <td colspan="${row.children.length}">
        <div class="preview">
          <div class="preview-head">
            <div class="preview-title">
              <strong>${symbol}</strong>
              <span class="muted">${stock ? [stock.name, stock.sector].filter(Boolean).join(" · ") : ""}</span>
              <div class="preview-facts">${html}</div>
            </div>
            <div class="preview-actions">
              <button type="button" class="chart-btn" data-act="reset">Reset view</button>
              <a class="chart-btn" href="${stockPageUrl(symbol)}">Full details &rarr;</a>
              <button type="button" class="chart-btn" data-act="close" aria-label="Close chart">&times;</button>
            </div>
          </div>
          <div class="chart-card preview-card">
            <div class="chart-legend"></div>
            <div class="chart-wrap preview-chart"><p class="status preview-msg">Loading chart…</p></div>
          </div>
        </div>
      </td>`;
    tr.addEventListener("click", (e) => e.stopPropagation());
    tr.querySelector('[data-act="close"]').addEventListener("click", closePreview);
    tr.querySelector('[data-act="reset"]').addEventListener("click", () => preview.view && preview.view.reset());
    row.after(tr);
    row.classList.add("previewing");
    preview.body = body;
    preview.symbol = symbol;
    sizePreview();
    tr.scrollIntoView({ block: "nearest", behavior: "smooth" });

    loadHistory(symbol).then((history) => {
      if (preview.symbol !== symbol || !tr.isConnected) return; // closed or replaced meanwhile
      const wrap = tr.querySelector(".preview-chart");
      if (!history) {
        wrap.innerHTML = `<p class="status preview-msg">No chart published for ${symbol}.
          <a href="${stockPageUrl(symbol)}">Open the stock page</a>.</p>`;
        return;
      }
      wrap.innerHTML = "";
      preview.view = StockChart.create(wrap, tr.querySelector(".chart-legend"), history, { setup, initialBars: 130 });
    });
  }

  function wireRows(body) {
    // A re-render (sort) replaces the rows: drop the old chart, reopen it under the same stock.
    const reopen = preview.body === body ? preview.symbol : null;
    if (reopen) { if (preview.view) preview.view.destroy(); preview.view = preview.body = preview.symbol = null; }
    body.querySelectorAll("tr[data-symbol]").forEach((row) => {
      const symbol = row.dataset.symbol;
      const hasChart = !preview.chartSymbols || preview.chartSymbols.has(symbol);
      if (hasChart) row.title = "Click for a quick chart";
      row.addEventListener("click", () => {
        if (!hasChart) { window.location.href = stockPageUrl(symbol); return; }
        if (preview.body === body && preview.symbol === symbol) closePreview();
        else openPreview(row, body);
      });
      if (reopen === symbol) openPreview(row, body);
    });
  }

  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closePreview(); });
  window.addEventListener("resize", sizePreview);

  // Wires sortable headers; `table.sortKey/sortDir` hold the current order.
  function makeSortable(tableId, table) {
    document.querySelectorAll(`#${tableId} th[data-key]`).forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.dataset.key;
        table.sortDir = table.sortKey === key ? -table.sortDir : (ASCENDING_FIRST.has(key) ? 1 : -1);
        table.sortKey = key;
        table.render();
      });
    });
  }

  // ---- Market direction banner -----------------------------------------------------

  const MARKET_TEXT = {
    uptrend: { label: "Uptrend", advice: "Conditions favour buying breakouts from sound setups." },
    caution: { label: "Caution", advice: "Mixed signals — be selective and keep positions small." },
    correction: { label: "Correction", advice: "Minervini avoids new buys in a correction; most breakouts fail. Build a watchlist instead." },
  };

  function sparkline(history) {
    const w = 180, h = 40, pad = 2;
    const values = history.flatMap((p) => [p.index, p.ma50]);
    const min = Math.min(...values), max = Math.max(...values);
    const x = (i) => pad + (i / (history.length - 1)) * (w - 2 * pad);
    const y = (v) => h - pad - ((v - min) / (max - min || 1)) * (h - 2 * pad);
    const path = (key) => history.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p[key]).toFixed(1)}`).join("");
    return `<svg class="spark" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" aria-hidden="true">
      <path d="${path("ma50")}" class="spark-ma"/><path d="${path("index")}" class="spark-idx"/></svg>`;
  }

  function renderMarket(m) {
    const el = document.getElementById("marketBanner");
    if (!m) return;
    const t = MARKET_TEXT[m.status];
    el.className = `market-banner ${m.status}`;
    el.innerHTML = `
      <div class="mb-main">
        <div class="mb-status">Market: <strong>${t.label}</strong></div>
        <div class="mb-detail">
          Equal-weight index of the screened stocks is <strong>${fmt(Math.abs(m.pct_vs_ma50))}% ${m.pct_vs_ma50 >= 0 ? "above" : "below"}</strong>
          its 50-day average, which is ${m.ma50_rising ? "rising" : "falling"}
          (${m.ma50_change_pct >= 0 ? "+" : ""}${fmt(m.ma50_change_pct)}% in 10 sessions).
          New 52-week highs / lows today: <strong>${m.new_52w_highs}</strong> / <strong>${m.new_52w_lows}</strong>.
        </div>
        <div class="mb-advice">${t.advice}</div>
      </div>
      <div class="mb-chart" title="Index (solid) vs 50-day average (dashed), last ${m.history.length} sessions">${sparkline(m.history)}</div>`;
    el.hidden = false;
  }

  function renderChanges(changes) {
    const el = document.getElementById("changesBar");
    if (!changes || !changes.previous_trading_date) { el.innerHTML = ""; return; }
    const reason = (d) => d.reasons.map((k) => CRITERIA_SHORT[k] || k).join(", ");
    const added = changes.new.length
      ? changes.new.map((s) => `<a href="${stockPageUrl(s)}" class="chg-new">${s}</a>`).join(" ")
      : "<span class=\"muted\">none</span>";
    const dropped = changes.dropped.length
      ? changes.dropped.map((d) => `<a href="${stockPageUrl(d.symbol)}" class="chg-drop" title="Now ${d.score}/8 — fails: ${reason(d)}">${d.symbol}</a>`).join(" ")
      : "<span class=\"muted\">none</span>";
    el.innerHTML = `<span>Since ${changes.previous_trading_date}:</span>
      <span>New candidates: ${added}</span><span>Dropped: ${dropped}</span>`;
  }

  // ---- Stage 2 screener tab -------------------------------------------------------

  const screener = { data: null, sortKey: "rank", sortDir: 1 };

  function stage2Cell(s) {
    if (!s.data_quality.sufficient_history) return badge(false, true);
    if (s.score === 8 && !s.data_quality.liquid) {
      return `<span class="badge warn" title="Passes all 8 rules, but average daily turnover is below Rs 50 lakh">illiquid</span>`;
    }
    const isNew = s.is_new_candidate ? ` <span class="badge new" title="Became a candidate this session">new</span>` : "";
    return badge(s.is_candidate, false) + isNew;
  }

  screener.render = function () {
    const data = screener.data;
    if (!data) return;
    document.getElementById("metaBar").innerHTML = `
      <span>As of: <strong>${data.as_of_trading_date || "n/a"}</strong></span>
      <span>Universe: <strong>${data.universe_size}</strong> equities</span>
      <span>Stage 2 candidates: <strong>${data.candidates_count}</strong></span>
      <span>Generated: ${new Date(data.generated_at).toLocaleString()}</span>
    `;
    const body = document.getElementById("stocksBody");
    body.innerHTML = sortRows(data.stocks, screener.sortKey, screener.sortDir).map((s) => `
      <tr data-symbol="${s.symbol}">
        <td class="rank">${s.rank ?? "—"}</td>
        <td>${s.symbol}</td>
        <td>${s.sector || "—"}</td>
        <td>${fmt(s.close)}</td>
        <td>${fmt(s.pct_from_52w_high, 1)}%</td>
        <td>${fmt(s.pct_above_52w_low, 1)}%</td>
        <td>${s.rs_percentile === null ? "—" : fmt(s.rs_percentile, 0)}</td>
        <td>${s.score}/8</td>
        <td>${stage2Cell(s)}</td>
      </tr>
    `).join("");
    wireRows(body);
  };

  // ---- Setups & breakouts tab -------------------------------------------------------

  const setups = { data: null, rows: [], sortKey: "order", sortDir: 1 };

  setups.render = function () {
    const data = setups.data;
    const meta = document.getElementById("setupsMeta");
    if (!data) {
      meta.textContent = "No setup data published yet.";
      return;
    }
    const c = data.counts;
    meta.innerHTML = `
      <span>Session: <strong>${data.as_of_trading_date || "n/a"}</strong></span>
      <span>Breakouts: <strong>${c.breakout}</strong>${c.breakout_low_volume ? ` (+${c.breakout_low_volume} low volume)` : ""}</span>
      <span>Ready: <strong>${c.ready}</strong></span>
      <span>Forming: <strong>${c.forming}</strong></span>
    `;
    const body = document.getElementById("setupsBody");
    if (!setups.rows.length) {
      body.innerHTML = `<tr class="empty"><td colspan="13">No VCP setups or breakouts among Trend Template stocks this session.</td></tr>`;
      return;
    }
    body.innerHTML = sortRows(setups.rows, setups.sortKey, setups.sortDir).map((s) => {
      const st = SETUP_STATUS[s.status];
      const footprint = s.contractions_pct && s.contractions_pct.length
        ? `${s.t_count}T · ${s.contractions_pct.map((d) => fmt(d, 1)).join(" → ")}%`
        : (s.breakout_type === "52w_high" ? "new 52w high" : "—");
      const missing = (s.missing_criteria || []).map((k) => CRITERIA_SHORT[k] || k).join(", ");
      const stage2 = `<span class="${s.is_candidate ? "candidate" : ""}" title="${missing ? "Fails: " + missing : "Passes all 8"}">#${s.screener_rank} · ${s.score}/8</span>`;
      const volToday = s.breakout_volume_ratio === null ? "—" : `${fmt(s.breakout_volume_ratio)}×`;
      const dry = s.volume_dry_up_ratio === null || s.volume_dry_up_ratio === undefined ? "—"
        : `<span class="${s.volume_dry_up_ratio <= 0.8 ? "good" : ""}">${fmt(s.volume_dry_up_ratio)}×</span>`;
      return `
        <tr data-symbol="${s.symbol}">
          <td class="rank">${s.order}</td>
          <td>${s.symbol}</td>
          <td><span class="badge ${st.cls}" title="${st.title}">${st.label}</span></td>
          <td>${fmt(s.close)}</td>
          <td><strong>${fmt(s.pivot)}</strong></td>
          <td class="${s.dist_to_pivot_pct <= 0 ? "up" : ""}">${s.dist_to_pivot_pct > 0 ? "−" : "+"}${fmt(Math.abs(s.dist_to_pivot_pct))}%</td>
          <td class="footprint">${footprint}</td>
          <td>${s.base_length ? `${s.base_length}d` : "—"}</td>
          <td>${s.tightness_pct === null || s.tightness_pct === undefined ? "—" : fmt(s.tightness_pct, 1) + "%"}</td>
          <td>${dry}</td>
          <td>${volToday}</td>
          <td>${fmt(s.stop)} <span class="muted">(${fmt(s.risk_pct, 1)}%)</span></td>
          <td>${stage2}</td>
        </tr>`;
    }).join("");
    wireRows(body);
  };

  // ---- Market activity tab --------------------------------------------------------

  const activity = { data: null, rows: [], sortKey: "order", sortDir: 1 };

  function withRank(value, rank) {
    return rank ? `${value} <span class="top-rank" title="Rank in this top 10">#${rank}</span>` : value;
  }

  activity.render = function () {
    const data = activity.data;
    const meta = document.getElementById("activityMeta");
    if (!data) {
      meta.textContent = "No market activity data published yet.";
      return;
    }
    const inAll = activity.rows.filter((r) => r.list_count === data.categories.length).length;
    meta.innerHTML = `
      <span>Session: <strong>${data.as_of_trading_date || "n/a"}</strong></span>
      <span>Unique stocks: <strong>${data.stocks.length}</strong> (from ${data.categories.length} × top ${data.top_n})</span>
      <span>In all ${data.categories.length} lists: <strong>${inAll}</strong></span>
    `;
    const body = document.getElementById("activityBody");
    body.innerHTML = sortRows(activity.rows, activity.sortKey, activity.sortDir).map((s) => {
      const changeCls = s.change_pct > 0 ? "up" : s.change_pct < 0 ? "down" : "";
      const chips = data.categories
        .filter((c) => s.ranks[c])
        .map((c) => `<span class="chip chip-${c}" title="${CATEGORY_TITLES[c]}">${CATEGORY_LABELS[c]}</span>`)
        .join("");
      const stage2 = s.screener_rank
        ? `<span class="${s.is_candidate ? "candidate" : ""}" title="Screener rank · Trend Template score">#${s.screener_rank} · ${s.score}/8</span>`
        : "—";
      return `
        <tr data-symbol="${s.symbol}">
          <td class="rank">${s.order}</td>
          <td>${s.symbol}</td>
          <td>${s.sector || "—"}</td>
          <td>${fmt(s.close)}</td>
          <td class="${changeCls}">${s.change_pct === null ? "—" : `${s.change_pct > 0 ? "+" : ""}${fmt(s.change_pct)}%`}</td>
          <td>${withRank(fmtInt(s.volume), s.ranks.volume)}</td>
          <td>${withRank(fmtInt(s.transactions), s.ranks.transactions)}</td>
          <td>${withRank(fmtRupees(s.turnover), s.ranks.turnover)}</td>
          <td class="chips">${chips}</td>
          <td>${stage2}</td>
        </tr>`;
    }).join("");
    wireRows(body);
  };

  // ---- Tabs (hash-based, so links and the browser Back button keep the tab) -----

  const TABS = ["screener", "setups", "activity"];

  function showTab(name) {
    const tab = TABS.includes(name) ? name : "screener";
    closePreview();
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      const active = btn.dataset.tab === tab;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    TABS.forEach((t) => { document.getElementById(`tab-${t}`).hidden = t !== tab; });
  }

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      history.replaceState(null, "", btn.dataset.tab === "screener" ? "#" : `#${btn.dataset.tab}`);
      showTab(btn.dataset.tab);
    });
  });
  window.addEventListener("hashchange", () => showTab(location.hash.slice(1)));
  showTab(location.hash.slice(1));

  makeSortable("stocksTable", screener);
  makeSortable("activityTable", activity);
  makeSortable("setupsTable", setups);

  // Which symbols have a published chart; until it loads, every row tries the quick-view.
  fetch("data/meta.json")
    .then((r) => (r.ok ? r.json() : null))
    .then((meta) => {
      if (!meta || !Array.isArray(meta.chart_symbols)) return;
      preview.chartSymbols = new Set(meta.chart_symbols);
      [screener, setups, activity].filter((t) => t.data).forEach((t) => t.render());
    })
    .catch((err) => console.error(err));

  fetch("data/setups.json")
    .then((r) => (r.ok ? r.json() : null))
    .then((data) => {
      setups.data = data;
      setups.rows = data
        ? data.stocks.map((s, i) => ({ ...s, order: i + 1, status_order: SETUP_STATUS_ORDER.indexOf(s.status) }))
        : [];
      setups.render();
    })
    .catch((err) => {
      setups.render();
      console.error(err);
    });

  fetch("data/candidates.json")
    .then((r) => r.json())
    .then((data) => {
      screener.data = data;
      renderMarket(data.market);
      renderChanges(data.changes);
      screener.render();
    })
    .catch((err) => {
      document.getElementById("metaBar").textContent =
        "No data yet — the daily scrape/screen pipeline hasn't published results.";
      console.error(err);
    });

  fetch("data/market_activity.json")
    .then((r) => (r.ok ? r.json() : null))
    .then((data) => {
      activity.data = data;
      activity.rows = data
        ? data.stocks.map((s, i) => ({ ...s, order: i + 1, list_count: s.categories.length }))
        : [];
      activity.render();
    })
    .catch((err) => {
      activity.render();
      console.error(err);
    });
})();
