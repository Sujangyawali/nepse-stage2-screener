import pytest

import scraper.fetch_backfill as backfill
import scraper.storage as storage


def _bar(day, close=10.0, volume=5.0):
    return {"date": day, "open": close, "high": close, "low": close, "close": close, "volume": volume, "source": "backfill_api"}


@pytest.fixture
def history(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "HISTORY_DIR", tmp_path)
    for symbol in ("NABIL", "ADBL"):
        storage.upsert_rows(symbol, [_bar("2026-12-01"), _bar("2026-12-03")])


def test_finds_sessions_missing_between_stored_ones(history, monkeypatch):
    days = ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]
    monkeypatch.setattr(backfill, "fetch_history_bars", lambda s: [_bar(d) for d in days])
    # Not before our first row, and not the day being processed.
    assert backfill.find_missed_sessions("2026-12-04") == ["2026-12-02"]


def test_a_day_without_trading_is_not_a_session(history, monkeypatch):
    monkeypatch.setattr(backfill, "fetch_history_bars", lambda s: [_bar("2026-12-02", volume=0)])
    assert backfill.find_missed_sessions("2026-12-04") == []


def test_fill_adds_only_the_wanted_dates_and_reports_errors(history, monkeypatch):
    def fetch(symbol):
        if symbol == "BAD":
            raise backfill.BackfillError("down")
        return [_bar("2026-12-01", 99), _bar("2026-12-02", 11), _bar("2026-12-04", 99)]

    monkeypatch.setattr(backfill, "fetch_history_bars", fetch)
    added, errors = backfill.fill_sessions(["NABIL", "BAD"], ["2026-12-02"])
    assert (added, list(errors)) == (1, ["BAD"])
    assert list(storage.load_history("NABIL")["close"]) == [10, 11, 10]
