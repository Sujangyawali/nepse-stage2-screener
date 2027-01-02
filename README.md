# NEPSE Stage 2 Screener

A stock screener for the Nepal Stock Exchange (NEPSE) that flags equities entering **Stage 2** of
Stan Weinstein's market cycle, using Mark Minervini's Trend Template from *Trade Like a Stock
Market Wizard*.

NEPSE has no public official API, so this project scrapes public pages instead:

- A daily GitHub Actions workflow scrapes [sharesansar.com](https://www.sharesansar.com/today-share-price)'s
  end-of-day price table and appends it to a per-symbol historical dataset committed in this repo.
- A screener computes 52-week highs/lows and relative strength, and evaluates each stock
  against an 8-point Minervini-style Trend Template built on **adaptive moving averages
  (AMA 20/50/150/200)** — the "Moving Average Adaptive" indicator exactly as NepseAlpha's daily chart computes it
(TradingView Charting Library's built-in `Moving Average Adaptive@tv-basicstudies-1`), so the values on the
  dashboard can be checked against NepseAlpha's 1D chart.
- Prices are back-adjusted for bonus and rights shares, in both the charts and the screener.
- Results are published as JSON and rendered by a static dashboard on GitHub Pages — no backend server.

See [TECHNICAL_DESIGN.md](TECHNICAL_DESIGN.md) for the full architecture, data model,
known limitations, and a debugging guide for common failure modes. See
[docs/DATA_LIMITATIONS.md](docs/DATA_LIMITATIONS.md) for the user-facing data-quality caveats
(corporate-action price adjustments, backfill coverage).

## Local development

```
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

# Scrape today's prices and append to history
python -m scraper.fetch_today --dry-run

# One-time (or occasional) setup: classify each symbol's sector so the screener
# can exclude mutual funds/debentures/promoter shares, then backfill history
python -m scraper.sector_filter
python -m scraper.fetch_backfill NABIL ADBL ...   # or loop over scraper.storage.known_symbols()
python -m scraper.corporate_actions               # bonus/rights events for price adjustment

# Run the full daily pipeline (scrape -> screen -> write docs/data/*.json).
# This never commits to git itself — that's a separate step the CI workflow does.
python -m scripts.run_daily

# Preview the dashboard
python -m http.server 8000 -d docs
```

## Repository layout

- `scraper/` — fetching, parsing, normalizing, and storing NEPSE price data.
- `screener/` — adaptive moving average, Trend Template evaluation, relative strength ranking.
- `data/` — source-of-truth historical CSVs (one file per symbol) and symbol metadata.
- `docs/` — GitHub Pages site (served from `main:/docs`) and the JSON data it reads.
- `scripts/run_daily.py` — orchestrates scrape → screen → publish, used by CI and locally.
- `.github/workflows/` — scheduled scraping/screening automation.
