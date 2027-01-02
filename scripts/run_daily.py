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
  - Missed sessions: GitHub sometimes starts a run so late that the page has moved on to the
    next session. Before storing today's rows, any recent session we don't have is filled in
    from the chart feed.
  - Bonus/rights ex-dates: the page's "Prev. Close" is the exchange's adjusted one, so a
    difference from our last stored close reveals the event (see scraper/corporate_actions.py).
    Neither of these two steps can fail the run; they print a warning instead.
  - Any scrape/parse/screen failure: propagates as a non-zero exit so CI goes red.
    Relying on "no git diff" alone to detect problems would silently mask a real
    break on a day that happens to legitimately produce no new row.
"""
import argparse
import json
import sys
from datetime import datetime, time

from scraper.config import LAST_RUN_PATH, TIMEZONE
from scraper.corporate_actions import (
    CorporateActionsError,
    adjustment_factor,
    load_corporate_actions,
    merge_events,
    refresh,
    save_corporate_actions,
)
from scraper.fetch_backfill import BackfillError, fill_sessions, find_missed_sessions
from scraper.fetch_today import fetch_today_html
from scraper.normalize import normalize_rows
from scraper.parse import parse_as_of_date, parse_today_rows
from scraper.sector_filter import load_symbols_meta
from scraper.storage import load_history, upsert_rows
from screener.build_output import run as run_screener


# NEPSE trades 11:00-15:00 NPT; sharesansar's page is final shortly after the close.
MARKET_SETTLED_AT = time(15, 15)


# Prev. Close vs our last close: below this it's rounding, above it a bonus/rights event.
PREV_CLOSE_TOLERANCE = 0.005
# How closely the official events must reproduce the page's adjusted Prev. Close.
EVENT_MATCH_TOLERANCE = 0.002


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


def _fill_missed_sessions(symbols: list, as_of_date: str) -> tuple:
    """-> (sessions filled, whether our history is known to be complete up to as_of_date)."""
    try:
        missed = find_missed_sessions(as_of_date)
        if not missed:
            return [], True
        added, errors = fill_sessions(symbols, missed)
    except BackfillError as exc:
        print(f"warning: could not check for missed sessions: {exc}")
        return [], False
    print(f"filled missed sessions {', '.join(missed)}: {added} rows")
    for symbol, error in errors.items():
        print(f"warning: {symbol}: {error}")
    return missed, not errors


def update_corporate_actions(rows: list, as_of_date: str, missed: list, history_complete: bool) -> list:
    """Record bonus/rights events taking effect today; returns the symbols with one.

    Must run before today's rows are stored. If official events don't explain the page's
    adjusted Prev. Close, the factor it implies is stored instead — but only when no session
    is missing, as otherwise an ordinary price move would look like an adjustment.
    """
    adjusted = {}
    for row in rows:
        history = load_history(row["symbol"])
        prev_close = row.get("prev_close")
        if history.empty or not prev_close or prev_close != prev_close:
            continue
        last_close = float(history["close"].iloc[-1])
        if abs(prev_close / last_close - 1) > PREV_CLOSE_TOLERANCE:
            adjusted[row["symbol"]] = (prev_close, last_close, history["date"].iloc[-1].strftime("%Y-%m-%d"))

    # An ex-date may have fallen on a missed session, so then every symbol needs a look.
    to_refresh = [row["symbol"] for row in rows] if missed else list(adjusted)
    if not to_refresh:
        return []
    actions = load_corporate_actions()
    try:
        actions, errors = refresh(to_refresh, actions, through=as_of_date)
    except CorporateActionsError as exc:
        errors = {"all symbols": str(exc)}
    for symbol, error in errors.items():
        print(f"warning: corporate actions for {symbol}: {error}")

    for symbol, (prev_close, last_close, last_date) in adjusted.items():
        factor = 1.0
        for event in actions.get(symbol, []):
            if last_date < event["ex_date"] <= as_of_date:
                factor *= adjustment_factor(event, last_close)
        if abs(last_close * factor / prev_close - 1) <= EVENT_MATCH_TOLERANCE:
            continue
        if not history_complete:
            print(f"warning: {symbol}: Prev. Close {prev_close} vs stored {last_close} not explained")
            continue
        observed = {
            "ex_date": as_of_date, "after": last_date,
            "factor": round(prev_close / last_close, 6), "source": "prev_close",
        }
        actions[symbol] = merge_events(actions.get(symbol, []), [observed])
        print(f"{symbol}: using the exchange's Prev. Close adjustment ({last_close} -> {prev_close})")
    save_corporate_actions(actions)
    return sorted(adjusted)


def main() -> int:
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

    missed, history_complete = _fill_missed_sessions([row["symbol"] for row in equity_rows], as_of_date)
    adjusted = update_corporate_actions(equity_rows, as_of_date, missed, history_complete)
    if adjusted:
        print(f"bonus/rights adjustments effective {as_of_date}: {', '.join(adjusted)}")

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

    result = run_screener()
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
    parser.parse_args()
    sys.exit(main())
