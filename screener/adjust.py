"""Back-adjust raw prices for bonus and rights shares.

data/history keeps the prices as traded. Prices before each ex-date are scaled by the same
factor NEPSE applies to that day's previous close, so the mechanical drop disappears and
the latest prices stay as traded. Volume is scaled the other way, which keeps close x volume
(our turnover estimate) unchanged.
"""
import pandas as pd

from scraper.corporate_actions import adjustment_factor

PRICE_COLUMNS = ("open", "high", "low", "close")


def _label(event: dict) -> str:
    if "factor" in event:
        return f"Price adjusted ×{event['factor']:.3f}"
    parts = []
    if event["bonus"]:
        parts.append(f"Bonus {event['bonus'] * 100:.4g}%")
    if event["right"]:
        parts.append(f"Right 1:{event['right']:.4g}")
    return " + ".join(parts)


def adjust_history(df: pd.DataFrame, events: list) -> tuple:
    """-> (adjusted copy of df, [{"date", "label", "factor"}]), df sorted oldest first.

    "date" is the first session traded at the adjusted price. Events outside the stored
    history don't apply.
    """
    if df.empty or not events:
        return df, []
    raw_close = df["close"]
    scale = pd.Series(1.0, index=df.index)
    applied = []
    for event in sorted(events, key=lambda e: e["ex_date"]):
        before = df["date"] < pd.Timestamp(event["ex_date"])
        position = int(before.sum())  # first session on or after the ex-date
        if position == 0 or position == len(df):
            continue
        factor = adjustment_factor(event, float(raw_close.iloc[position - 1]))
        scale[before] *= factor
        applied.append({
            "date": df["date"].iloc[position].strftime("%Y-%m-%d"),
            "label": _label(event),
            "factor": round(factor, 6),
        })
    if not applied:
        return df, []
    adjusted = df.copy()
    for column in PRICE_COLUMNS:
        if column in adjusted.columns:
            adjusted[column] = adjusted[column] * scale
    if "volume" in adjusted.columns:
        adjusted["volume"] = adjusted["volume"] / scale
    return adjusted, applied
