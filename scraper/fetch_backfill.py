"""
One-time (or occasional) historical backfill using sharesansar's own TradingView
UDF-compatible chart datafeed (the same one that powers the "Charts" tab on each
company page: https://www.sharesansar.com/company/<symbol>).

Confirmed by direct testing (see plan spike):
  GET https://www.sharesansar.com/company-chart/history
      ?symbol=<SYMBOL>&resolution=D&from=<unix>&to=<unix>&countback=<n>
  -> {"t": [...], "o": [...], "h": [...], "l": [...], "c": [...], "v": [...], "s": "ok"}

No auth/session/CSRF is required. The `countback` param is mandatory — omitting it makes
the server return {"s": "no_data"} regardless of from/to. The server also appears to ignore
`from`/`to` as a lower/upper bound and simply returns as much history as it has (observed:
~320 trading sessions back to ~2025-02-27), so `countback` is set generously and the full
returned range is used as-is.
"""
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import requests

from scraper.config import (
    HISTORY_COUNTBACK,
    HISTORY_URL,
    MAX_PARALLEL_REQUESTS,
    REQUEST_HEADERS,
    REQUEST_TIMEOUT,
)
from scraper.storage import insert_missing_rows, load_history

# Liquid stocks that trade every session, used to tell which days the market was open.
REFERENCE_SYMBOLS = ("NABIL", "ADBL", "NICA", "HDL")
MISSED_SESSION_LOOKBACK = 30  # sessions


class BackfillError(Exception):
    pass


def fetch_history_bars(symbol: str, retries: int = 3, backoff_seconds: float = 1.5) -> list:
    now = int(time.time())
    params = {
        "symbol": symbol,
        "resolution": "D",
        "from": 0,
        "to": now,
        "countback": HISTORY_COUNTBACK,
    }
    last_exc = None
    for attempt in range(1, retries + 1):
        try:
            response = requests.get(
                HISTORY_URL, params=params, headers=REQUEST_HEADERS, timeout=REQUEST_TIMEOUT
            )
            response.raise_for_status()
            payload = response.json()
            if payload.get("s") != "ok":
                return []
            rows = []
            for t, o, h, l, c, v in zip(
                payload["t"], payload["o"], payload["h"], payload["l"], payload["c"], payload["v"]
            ):
                date = datetime.fromtimestamp(int(t), tz=timezone.utc).date().isoformat()
                rows.append({
                    "date": date,
                    "open": float(o),
                    "high": float(h),
                    "low": float(l),
                    "close": float(c),
                    "volume": float(v),
                    "source": "backfill_api",
                })
            return rows
        except (requests.RequestException, ValueError, KeyError) as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(backoff_seconds * attempt)
    raise BackfillError(f"failed to fetch history for {symbol} after {retries} attempts") from last_exc


def find_missed_sessions(before: str, lookback: int | None = MISSED_SESSION_LOOKBACK) -> list:
    """Sessions earlier than `before` that the chart feed has and our history doesn't.

    Judged on REFERENCE_SYMBOLS: a day counts as stored if any of them has it, and as a
    session if at least two traded.
    """
    counts, stored = {}, set()
    for symbol in REFERENCE_SYMBOLS:
        stored |= {d.strftime("%Y-%m-%d") for d in load_history(symbol)["date"]}
        for bar in fetch_history_bars(symbol):
            counts[bar["date"]] = counts.get(bar["date"], 0) + (bar["volume"] > 0)
    if not stored:
        return []
    sessions = sorted(d for d, n in counts.items() if n >= 2 and min(stored) < d < before)
    if lookback is not None:
        sessions = sessions[-lookback:]
    return [d for d in sessions if d not in stored]


def fill_sessions(symbols: list, dates: list) -> tuple:
    """Add the given sessions for every symbol; returns (rows added, {symbol: error})."""
    wanted = set(dates)

    def fetch(symbol):
        try:
            return symbol, [b for b in fetch_history_bars(symbol) if b["date"] in wanted], None
        except BackfillError as exc:
            return symbol, [], str(exc)

    added, errors = 0, {}
    with ThreadPoolExecutor(MAX_PARALLEL_REQUESTS) as pool:
        for symbol, bars, error in pool.map(fetch, symbols):
            if error:
                errors[symbol] = error
            # Only between rows we hold: never extend a symbol's history backwards here.
            history = load_history(symbol)
            if bars and len(history):
                first = history["date"].iloc[0].strftime("%Y-%m-%d")
                added += insert_missing_rows(symbol, [b for b in bars if b["date"] > first])
    return added, errors


if __name__ == "__main__":
    import sys

    symbols = sys.argv[1:]
    if not symbols:
        print("usage: python -m scraper.fetch_backfill SYMBOL [SYMBOL ...]")
        raise SystemExit(1)

    for symbol in symbols:
        bars = fetch_history_bars(symbol)
        if not bars:
            print(f"{symbol}: no data")
            continue
        added = insert_missing_rows(symbol, bars)
        df = load_history(symbol)
        print(f"{symbol}: {len(bars)} bars fetched, {added} new, {len(df)} rows in history now "
              f"({df.iloc[0]['date']:%Y-%m-%d} to {df.iloc[-1]['date']:%Y-%m-%d})")
        time.sleep(0.5)
