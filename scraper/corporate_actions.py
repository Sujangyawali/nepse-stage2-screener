"""
Bonus and rights share events, used to back-adjust prices (see screener/adjust.py).

Stored in data/meta/corporate_actions.json as {symbol: [event, ...]}. An event is either
  {"ex_date", "bonus", "right", "right_price", "source": "sharesansar"}
      bonus and right are new shares per existing share (23.75% -> 0.2375, 1:0.5 -> 0.5)
  {"ex_date", "after", "factor", "source": "prev_close"}
      a fallback taken from the exchange's own adjusted previous close, for when
      sharesansar's event tables don't (yet) explain it, or for a split. It covers
      everything after the session `after`, up to and including ex_date.

Cash dividends are deliberately ignored: NEPSE doesn't adjust the previous close for them.

The event tables are the DataTables POST endpoints behind the "Dividend" and "Right Share"
tabs on a company page. They need a session's CSRF token and sharesansar's company id, and
both come from any one company page.
"""
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from scraper.config import (
    COMPANY_PAGE_URL,
    CORPORATE_ACTIONS_PATH,
    DIVIDEND_URL,
    MAX_PARALLEL_REQUESTS,
    REQUEST_HEADERS,
    REQUEST_TIMEOUT,
    RIGHT_SHARE_URL,
)

DEFAULT_RIGHT_PRICE = 100.0  # NEPSE par value, used when the table has no issue price


class CorporateActionsError(Exception):
    pass


def _number(value) -> float:
    try:
        return float(str(value or "").replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def _iso_date(value):
    """'2027-01-01 [Closed]' (possibly wrapped in markup) -> '2027-01-01'; None if absent."""
    match = re.search(r"\d{4}-\d{2}-\d{2}", str(value or ""))
    return match.group(0) if match else None


def parse_right_ratio(value) -> float:
    """'1:0.50' (held:new) -> new shares per share held; 0.0 if it isn't a ratio."""
    match = re.fullmatch(r"\s*([\d.]+)\s*:\s*([\d.]+)\s*", str(value or ""))
    if not match:
        return 0.0
    held, new = _number(match.group(1)), _number(match.group(2))
    return new / held if held else 0.0


def parse_events(dividends: list, rights: list) -> list:
    """Raw table rows -> events sorted by date, merging a bonus and a right on the same day."""
    events = {}

    def event(day):
        return events.setdefault(day, {
            "ex_date": day, "bonus": 0.0, "right": 0.0,
            "right_price": DEFAULT_RIGHT_PRICE, "source": "sharesansar",
        })

    for row in dividends:
        day, bonus = _iso_date(row.get("bookclose_date")), _number(row.get("bonus_share")) / 100
        if day and bonus > 0:
            entry = event(day)
            entry["bonus"] = round(entry["bonus"] + bonus, 8)
    for row in rights:
        day, right = _iso_date(row.get("final_date")), parse_right_ratio(row.get("ratio_value"))
        if day and right > 0:
            entry = event(day)
            entry["right"] = round(entry["right"] + right, 8)
            entry["right_price"] = _number(row.get("issue_price")) or DEFAULT_RIGHT_PRICE
    return [events[day] for day in sorted(events)]


def adjustment_factor(event: dict, prev_close: float) -> float:
    """What to multiply prices before the event by; prev_close is the last raw close before it."""
    if "factor" in event:
        return event["factor"]
    bonus, right = event["bonus"], event["right"]
    return (prev_close + event["right_price"] * right) / (1 + bonus + right) / prev_close


def merge_events(official: list, existing: list) -> list:
    """Freshly fetched events plus the observed factors we already hold.

    An observed factor is the exchange's own number, so it wins over official events it covers.
    """
    observed = [e for e in existing if "factor" in e]

    def covered(event):
        return any(o["after"] < event["ex_date"] <= o["ex_date"] for o in observed)

    return sorted([e for e in official if not covered(e)] + observed, key=lambda e: e["ex_date"])


class EventsClient:
    """One CSRF session, reused for every company."""

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update(REQUEST_HEADERS)
        html = self._request("GET", COMPANY_PAGE_URL.format(slug="nabil")).text
        token = re.search(r'name="_token" content="([^"]+)', html)
        start = html.find("cmpjson = ")
        if token is None or start < 0:
            raise CorporateActionsError("company page has no CSRF token or company list — page structure may have changed")
        self.token = token.group(1)
        companies, _ = json.JSONDecoder().raw_decode(html[start + len("cmpjson = "):])
        self.company_ids = {c["symbol"].strip().upper(): c["id"] for c in companies}

    def _request(self, method, url, retries: int = 3, backoff_seconds: float = 1.5, **kwargs):
        for attempt in range(1, retries + 1):
            try:
                response = self.session.request(method, url, timeout=REQUEST_TIMEOUT, **kwargs)
                response.raise_for_status()
                return response
            except requests.RequestException as exc:
                if attempt == retries:
                    raise CorporateActionsError(f"failed to fetch {url} after {retries} attempts") from exc
                time.sleep(backoff_seconds * attempt)

    def _table(self, url, company_id) -> list:
        response = self._request(
            "POST", url,
            data={"draw": 1, "start": 0, "length": 50, "company": company_id},
            headers={"X-CSRF-Token": self.token, "X-Requested-With": "XMLHttpRequest"},
        )
        try:
            return response.json()["data"]
        except (ValueError, KeyError) as exc:
            raise CorporateActionsError(f"unexpected response from {url}") from exc

    def events(self, symbol: str) -> list:
        company_id = self.company_ids.get(symbol)
        if company_id is None:
            raise CorporateActionsError(f"no sharesansar company id for {symbol}")
        return parse_events(self._table(DIVIDEND_URL, company_id), self._table(RIGHT_SHARE_URL, company_id))


def fetch_events(symbols: list) -> tuple:
    """-> ({symbol: events}, {symbol: error}) — one bad symbol doesn't lose the others."""
    if not symbols:
        return {}, {}
    client = EventsClient()

    def fetch(symbol):
        try:
            return symbol, client.events(symbol), None
        except CorporateActionsError as exc:
            return symbol, None, str(exc)

    events, errors = {}, {}
    with ThreadPoolExecutor(MAX_PARALLEL_REQUESTS) as pool:
        for symbol, found, error in pool.map(fetch, symbols):
            if error is None:
                events[symbol] = found
            else:
                errors[symbol] = error
    return events, errors


def load_corporate_actions() -> dict:
    if not CORPORATE_ACTIONS_PATH.exists():
        return {}
    return json.loads(CORPORATE_ACTIONS_PATH.read_text())


def save_corporate_actions(actions: dict) -> None:
    CORPORATE_ACTIONS_PATH.parent.mkdir(parents=True, exist_ok=True)
    kept = {symbol: events for symbol, events in actions.items() if events}
    CORPORATE_ACTIONS_PATH.write_text(json.dumps(kept, indent=1, sort_keys=True) + "\n")


def refresh(symbols: list, actions: dict, through: str) -> tuple:
    """Re-fetch `symbols` into a copy of `actions`; returns (actions, errors).

    Events after `through` (the latest session) are left out: book-close dates get
    rescheduled, and the daily run picks each one up when it takes effect.
    """
    fetched, errors = fetch_events(symbols)
    updated = dict(actions)
    for symbol, events in fetched.items():
        current = [e for e in events if e["ex_date"] <= through]
        updated[symbol] = merge_events(current, actions.get(symbol, []))
    return updated, errors


if __name__ == "__main__":
    import sys

    from scraper.config import LAST_RUN_PATH
    from scraper.storage import known_symbols

    targets = [s.upper() for s in sys.argv[1:]] or known_symbols()
    last_session = json.loads(LAST_RUN_PATH.read_text())["last_trading_date"]
    result, failed = refresh(targets, load_corporate_actions(), last_session)
    save_corporate_actions(result)
    print(f"refreshed {len(targets) - len(failed)} symbols -> {CORPORATE_ACTIONS_PATH}")
    for symbol, error in failed.items():
        print(f"warning: {symbol}: {error}")
    raise SystemExit(1 if failed else 0)
