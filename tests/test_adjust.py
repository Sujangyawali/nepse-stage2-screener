import pandas as pd
import pytest

from scraper.corporate_actions import merge_events, parse_events, parse_right_ratio
from screener.adjust import adjust_history


def _df(closes, start="2026-12-28"):
    c = [float(x) for x in closes]
    return pd.DataFrame({
        "date": pd.date_range(start, periods=len(c), freq="D"),
        "open": c, "high": c, "low": c, "close": c, "volume": 100.0, "turnover": 7.0,
    })


def _event(day, bonus=0.0, right=0.0):
    return {"ex_date": day, "bonus": bonus, "right": right, "right_price": 100.0, "source": "sharesansar"}


@pytest.mark.parametrize("prev,bonus,right,expected", [
    (718.5, 0.2375, 1.0, 365.81),  # SAHAS 2027-01-01: bonus + right, the exchange's own figure
    (330.5, 0.05, 0.0, 314.76),    # CHCL 2027-01-01: bonus only
    (325.0, 0.0, 0.5, 250.0),      # NICA 2026-11-27: right only
])
def test_matches_the_exchange_prev_close(prev, bonus, right, expected):
    df, applied = adjust_history(_df([prev, expected]), [_event("2026-12-29", bonus, right)])
    assert df["close"].iloc[0] == pytest.approx(expected, abs=0.01)
    assert df["close"].iloc[1] == expected  # prices from the ex-date on stay as traded
    assert applied[0]["date"] == "2026-12-29"


def test_keeps_rupee_value_and_raw_input():
    raw = _df([200, 100])
    df, _ = adjust_history(raw, [_event("2026-12-29", 1.0)])
    assert list(df["close"] * df["volume"]) == [20000, 10000]
    assert list(df["turnover"]) == [7, 7]
    assert list(raw["close"]) == [200, 100]


def test_several_events_compound():
    df, applied = adjust_history(_df([400, 200, 200, 100]), [_event("2026-12-31", 1.0), _event("2026-12-29", 1.0)])
    assert list(df["close"]) == [100, 100, 100, 100]
    assert [a["label"] for a in applied] == ["Bonus 100%", "Bonus 100%"]


def test_holiday_ex_date_applies_from_the_next_session():
    df = _df([200, 100])
    df["date"] = pd.to_datetime(["2026-12-24", "2026-12-28"])
    _, applied = adjust_history(df, [_event("2026-12-25", 1.0)])
    assert applied[0]["date"] == "2026-12-28"


@pytest.mark.parametrize("day", ["2026-12-28", "2020-01-01", "2027-06-01"])
def test_events_outside_the_history_do_nothing(day):
    df, applied = adjust_history(_df([200, 190]), [_event(day, 1.0)])
    assert list(df["close"]) == [200, 190] and applied == []


@pytest.mark.parametrize("text,ratio", [
    ("1:1", 1), ("1: 1", 1), ("1:0.50", 0.5), ("100:43.238278", 0.43238278), ("4:1", 0.25),
    ("", 0), (None, 0), ("0:1", 0), ("TBA", 0),
])
def test_right_ratio(text, ratio):
    assert parse_right_ratio(text) == pytest.approx(ratio)


def test_parse_events_merges_same_day_and_skips_undated_or_cash_only():
    events = parse_events(
        [{"bonus_share": "23.75", "bookclose_date": "2027-01-01 [Closed]"},
         {"bonus_share": "10.00", "bookclose_date": ""},
         {"bonus_share": "0.00", "bookclose_date": "2025-01-01"}],
        [{"ratio_value": "1:1", "issue_price": "100.00", "final_date": "2027-01-01"},
         {"ratio_value": "1:1", "issue_price": "100.00", "final_date": None}],
    )
    assert events == [_event("2027-01-01", 0.2375, 1.0)]


def test_observed_factor_replaces_only_the_events_it_covers():
    observed = {"ex_date": "2026-12-29", "after": "2026-12-24", "factor": 0.9, "source": "prev_close"}
    earlier, covered = _event("2026-12-20", 0.1), _event("2026-12-26", 0.1)
    assert merge_events([earlier, covered], [observed]) == [earlier, observed]
