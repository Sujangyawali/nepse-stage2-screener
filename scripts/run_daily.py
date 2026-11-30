"""
Orchestrates one full pipeline run: scrape today's prices -> append to history ->
run the screener -> publish docs/data/*.json. Used by both CI (.github/workflows/
daily_scrape.yml) and local development.

Distinguishes two outcomes deliberately:
  - No new trading session yet (as_of date unchanged since the last run): a clean,
    expected no-op. Exits 0 without touching history or docs/data.
  - Market still open (the page already shows today's session but it's before
    MARKET_SETTLED_AT NPT): also a clean no-op. Storing those mid-session prices would
    leave a partial bar as the day's final one, since the day is then marked processed.
  - Any scrape/parse/screen failure: propagates as a non-zero exit so CI goes red.
    Relying on "no git diff" alone to detect problems would silently mask a real
    break on a day that happens to legitimately produce no new row.
"""
import argparse
import json
import sys
from datetime import datetime, time

from scraper.config import LAST_RUN_PATH, TIMEZONE
from scraper.fetch_today import fetch_today_html
from scraper.normalize import normalize_rows
from scraper.parse import parse_as_of_date, parse_today_rows
from scraper.sector_filter import load_symbols_meta
from scraper.storage import upsert_rows
from screener.build_output import run as run_screener


# NEPSE trades 11:00-15:00 NPT; sharesansar's page is final shortly after the close.
MARKET_SETTLED_AT = time(15, 15)


def _now():
    return datetime.now(TIMEZONE)


def _session_still_open(as_of_date: str, now: datetime) -> bool:
    """True if the page shows today's session before its prices have settled."""
    return as_of_date == now.date().isoformat() and now.time() < MARKET_SETTLED_AT


def _read_last_trading_date():
    if not LAST_RUN_PATH.exists():
        return None
    return json.loads(LAST_RUN_PATH.read_text()).get("last_trading_date")


def _write_last_run(as_of_date: str):
    LAST_RUN_PATH.parent.mkdir(parents=True, exist_ok=True)
    LAST_RUN_PATH.write_text(json.dumps({
        "last_trading_date": as_of_date,
        "run_at": datetime.now(TIMEZONE).isoformat(),
    }, indent=2))


def main(write_history_for_all: bool = False) -> int:
    html = fetch_today_html()
    as_of_date = parse_as_of_date(html)

    now = _now()
    if _session_still_open(as_of_date, now):
        print(
            f"market session {as_of_date} not settled yet (now {now:%H:%M} NPT, "
            f"prices are final after {MARKET_SETTLED_AT:%H:%M}) — skipping"
        )
        return 0

    last_trading_date = _read_last_trading_date()
    if last_trading_date == as_of_date:
        print(f"no new trading session (as_of={as_of_date} already processed) — skipping")
        return 0

    raw_rows = parse_today_rows(html)
    rows = normalize_rows(raw_rows)

    # Only store history for symbols already classified as equity (see scraper/sector_filter.py).
    # This also sidesteps a real NEPSE data quirk: debenture/bond symbols encode a Nepali
    # fiscal-year range directly in the ticker (e.g. "NICD83/84"), which isn't safe to use
    # as a filename — and we'd never screen those instruments anyway. A newly listed equity
    # not yet classified is skipped here too, until scraper/sector_filter.py is next run.
    meta = load_symbols_meta()
    equity_rows = [row for row in rows if meta.get(row["symbol"], {}).get("is_equity", False)]
    skipped = len(rows) - len(equity_rows)

    for row in equity_rows:
        upsert_rows(row["symbol"], [{
            "date": as_of_date,
            "open": row["open"],
            "high": row["high"],
            "low": row["low"],
            "close": row["close"],
            "volume": row["volume"],
            "turnover": row.get("turnover"),
            "transactions": row.get("transactions"),
            "source": "daily_scrape",
        }])

    print(f"appended {len(equity_rows)} symbol rows for {as_of_date} ({skipped} non-equity/unclassified skipped)")

    result = run_screener(write_history_for_all=write_history_for_all)
    print(
        f"screener: universe_size={result['universe_size']} "
        f"candidates={result['candidates_count']}"
    )

    _write_last_run(as_of_date)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Scrape today's prices, update history, and rebuild docs/data/*.json. "
        "Never commits to git itself — that's handled by the CI workflow."
    )
    parser.add_argument("--all-history", action="store_true", help="write chart history JSON for every equity, not just candidates")
    args = parser.parse_args()
    sys.exit(main(write_history_for_all=args.all_history))
