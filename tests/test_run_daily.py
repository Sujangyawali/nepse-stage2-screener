import json
from datetime import datetime

import pytest

import scraper.corporate_actions as corporate_actions
import scraper.storage as storage
import scripts.run_daily as run_daily
from scraper.config import TIMEZONE


@pytest.fixture(autouse=True)
def offline(tmp_path, monkeypatch):
    """No test here may reach the network or the real data files."""
    monkeypatch.setattr(storage, "HISTORY_DIR", tmp_path / "history")
    monkeypatch.setattr(corporate_actions, "CORPORATE_ACTIONS_PATH", tmp_path / "corporate_actions.json")
    monkeypatch.setattr(run_daily, "find_missed_sessions", lambda before: [])
    monkeypatch.setattr(corporate_actions, "fetch_events", lambda symbols: ({}, {s: "offline" for s in symbols}))


def test_noop_when_as_of_date_unchanged(tmp_path, monkeypatch):
    last_run_path = tmp_path / "last_run.json"
    last_run_path.write_text(json.dumps({"last_trading_date": "2026-07-23"}))
    monkeypatch.setattr(run_daily, "LAST_RUN_PATH", last_run_path)
    monkeypatch.setattr(run_daily, "fetch_today_html", lambda: "<html></html>")
    monkeypatch.setattr(run_daily, "parse_as_of_date", lambda html: "2026-07-23")

    called = {"screener_ran": False}
    monkeypatch.setattr(run_daily, "run_screener", lambda **kw: called.update(screener_ran=True))

    exit_code = run_daily.main()

    assert exit_code == 0
    assert called["screener_ran"] is False


def test_runs_pipeline_when_new_trading_session(tmp_path, monkeypatch):
    last_run_path = tmp_path / "last_run.json"
    last_run_path.write_text(json.dumps({"last_trading_date": "2026-07-22"}))
    monkeypatch.setattr(run_daily, "LAST_RUN_PATH", last_run_path)
    monkeypatch.setattr(run_daily, "fetch_today_html", lambda: "<html></html>")
    monkeypatch.setattr(run_daily, "parse_as_of_date", lambda html: "2026-07-23")
    monkeypatch.setattr(run_daily, "parse_today_rows", lambda html: [{"symbol": "TEST", "name": "Test"}])
    monkeypatch.setattr(run_daily, "normalize_rows", lambda rows: [
        {"symbol": "TEST", "open": 1, "high": 2, "low": 1, "close": 1.5, "volume": 100},
        {"symbol": "DEBENTURE83/84", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1},
    ])
    monkeypatch.setattr(run_daily, "load_symbols_meta", lambda: {"TEST": {"is_equity": True}})

    upserted = []
    monkeypatch.setattr(run_daily, "upsert_rows", lambda symbol, rows: upserted.append((symbol, rows)))
    monkeypatch.setattr(
        run_daily, "run_screener", lambda **kw: {"universe_size": 1, "candidates_count": 0}
    )

    exit_code = run_daily.main()

    assert exit_code == 0
    assert upserted == [("TEST", [{
        "date": "2026-07-23", "open": 1, "high": 2, "low": 1, "close": 1.5,
        "volume": 100, "turnover": None, "transactions": None, "source": "daily_scrape",
    }])]
    assert json.loads(last_run_path.read_text())["last_trading_date"] == "2026-07-23"


def _guard_setup(tmp_path, monkeypatch, now):
    last_run_path = tmp_path / "last_run.json"
    last_run_path.write_text(json.dumps({"last_trading_date": "2026-11-27"}))
    monkeypatch.setattr(run_daily, "LAST_RUN_PATH", last_run_path)
    monkeypatch.setattr(run_daily, "fetch_today_html", lambda: "<html></html>")
    monkeypatch.setattr(run_daily, "parse_as_of_date", lambda html: "2026-11-30")
    monkeypatch.setattr(run_daily, "_now", lambda: datetime(2026, 11, 30, *now, tzinfo=TIMEZONE))
    calls = []
    monkeypatch.setattr(run_daily, "parse_today_rows", lambda html: calls.append("parsed") or [])
    monkeypatch.setattr(run_daily, "normalize_rows", lambda rows: [])
    monkeypatch.setattr(run_daily, "load_symbols_meta", lambda: {})
    monkeypatch.setattr(run_daily, "run_screener", lambda **kw: {"universe_size": 0, "candidates_count": 0})
    return last_run_path, calls


def test_skips_while_todays_session_is_still_trading(tmp_path, monkeypatch):
    last_run_path, calls = _guard_setup(tmp_path, monkeypatch, (13, 30))

    assert run_daily.main() == 0
    assert calls == []
    # Not marked processed, so the evening run still stores the final prices.
    assert json.loads(last_run_path.read_text())["last_trading_date"] == "2026-11-27"


def test_stores_todays_session_once_settled(tmp_path, monkeypatch):
    last_run_path, calls = _guard_setup(tmp_path, monkeypatch, (16, 0))

    assert run_daily.main() == 0
    assert calls == ["parsed"]
    assert json.loads(last_run_path.read_text())["last_trading_date"] == "2026-11-30"


def test_previous_session_is_stored_during_next_days_trading_hours():
    # A run at 13:00 while the page still shows yesterday (e.g. before the update) is fine.
    now = datetime(2026, 12, 1, 13, 0, tzinfo=TIMEZONE)
    assert run_daily._session_still_open("2026-11-30", now) is False


# ---- Missed sessions and bonus/rights detection ---------------------------------------


def _bar(day, close):
    return {"date": day, "open": close, "high": close, "low": close, "close": close, "volume": 10, "source": "t"}


def _event(day, bonus=0.0, right=0.0):
    return {"ex_date": day, "bonus": bonus, "right": right, "right_price": 100.0, "source": "sharesansar"}


def _official(monkeypatch, events):
    asked = []

    def fetch(symbols):
        asked.extend(symbols)
        return {s: events.get(s, []) for s in symbols}, {}

    monkeypatch.setattr(corporate_actions, "fetch_events", fetch)
    return asked


SAHAS_ROW = {"symbol": "SAHAS", "close": 392.9, "prev_close": 365.81}


def test_adjusted_prev_close_records_the_official_event(monkeypatch):
    storage.upsert_rows("SAHAS", [_bar("2026-12-31", 718.5)])
    storage.upsert_rows("NABIL", [_bar("2026-12-31", 561.0)])
    asked = _official(monkeypatch, {"SAHAS": [_event("2027-01-01", 0.2375, 1.0), _event("2027-06-01", 0.5)]})

    rows = [SAHAS_ROW, {"symbol": "NABIL", "close": 564.0, "prev_close": 561.0}]
    assert run_daily.update_corporate_actions(rows, "2027-01-01", [], True) == ["SAHAS"]

    assert asked == ["SAHAS"]  # an unchanged Prev. Close costs no request
    # The event still in the future isn't stored.
    assert corporate_actions.load_corporate_actions() == {"SAHAS": [_event("2027-01-01", 0.2375, 1.0)]}


@pytest.mark.parametrize("events", [[], [_event("2027-01-01", 0.05)]])
def test_falls_back_to_the_observed_factor(monkeypatch, events):
    storage.upsert_rows("SAHAS", [_bar("2026-12-31", 718.5)])
    _official(monkeypatch, {"SAHAS": events})

    run_daily.update_corporate_actions([SAHAS_ROW], "2027-01-01", [], True)

    [stored] = corporate_actions.load_corporate_actions()["SAHAS"]
    assert stored["factor"] == pytest.approx(365.81 / 718.5, abs=1e-6)
    assert (stored["after"], stored["ex_date"]) == ("2026-12-31", "2027-01-01")


def test_observed_factor_survives_a_failed_event_lookup():
    storage.upsert_rows("SAHAS", [_bar("2026-12-31", 718.5)])
    run_daily.update_corporate_actions([SAHAS_ROW], "2027-01-01", [], True)
    assert "factor" in corporate_actions.load_corporate_actions()["SAHAS"][0]


def test_no_observed_factor_when_history_may_have_a_hole(monkeypatch):
    # A missing session makes an ordinary price move look like an adjustment.
    storage.upsert_rows("NABIL", [_bar("2026-12-29", 600.0)])
    _official(monkeypatch, {})
    row = {"symbol": "NABIL", "close": 564.0, "prev_close": 561.0}
    run_daily.update_corporate_actions([row], "2027-01-01", [], False)
    assert corporate_actions.load_corporate_actions() == {}


def test_missed_session_refreshes_every_symbol(monkeypatch):
    storage.upsert_rows("NABIL", [_bar("2026-12-31", 561.0)])
    asked = _official(monkeypatch, {"NABIL": [_event("2026-12-30", 0.05)]})
    row = {"symbol": "NABIL", "close": 564.0, "prev_close": 561.0}
    run_daily.update_corporate_actions([row], "2027-01-01", ["2026-12-30"], True)
    assert asked == ["NABIL"]
    assert corporate_actions.load_corporate_actions()["NABIL"][0]["bonus"] == 0.05


def test_feed_failure_does_not_stop_the_run(monkeypatch):
    def broken(before):
        raise run_daily.BackfillError("down")

    monkeypatch.setattr(run_daily, "find_missed_sessions", broken)
    assert run_daily._fill_missed_sessions(["NABIL"], "2027-01-01") == ([], False)
