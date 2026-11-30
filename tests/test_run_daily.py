import json
from datetime import datetime

from scraper.config import TIMEZONE

import scripts.run_daily as run_daily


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
