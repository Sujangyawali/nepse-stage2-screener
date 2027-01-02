# Data Limitations

This screener is built entirely on scraped public web pages — NEPSE has no official public
API. Please understand these limitations before acting on anything shown here.

## Historical price depth

Historical daily prices come from sharesansar.com's own charting data feed, which only goes
back to approximately **2025-02-27** (~320 trading sessions at the time this was written).
This is enough for the 200-day moving average the Trend Template needs, but stocks listed
or actively traded for less time than that will show as "insufficient history" rather than
being scored.

## Prices are adjusted for bonus and rights shares

A bonus or rights issue causes a mechanical one-day price drop that has nothing to do with the
company's performance. Prices before each ex-date are scaled down by the same formula NEPSE
uses for that day's previous close, so charts, moving averages, 52-week highs/lows, relative
strength and setups are all comparable across the event. An "A" on the chart marks each
ex-date. This means **older prices shown here differ from what the stock traded at then**;
prices since the latest ex-date are as traded.

Cash dividends are not adjusted for, which matches NEPSE's own previous close. Event dates and
ratios come from sharesansar.com. If a move of more than 18% in one session isn't explained by
a known event, the stock still gets a `possible_corporate_action_gap` warning; check its news
before trusting its scorecard.

## Sessions filled in later

If the daily job starts too late to catch a session, that day is filled in afterwards from the
chart feed. Those days have no turnover or transaction counts.

## Moving averages match NepseAlpha's "Moving Average Adaptive"

The AMA 20/50/150/200 values are computed exactly like the "Moving Average Adaptive"
indicator on NepseAlpha's **daily (1D)** chart. Compare against the 1D chart — the 1h or
other timeframes use different bars and will show different values.

With this indicator a longer period reacts *faster* than a shorter one, so in a strong
uptrend AMA 200 sits closest to price. Because of that, the Trend Template here checks that
price is above the AMAs rather than Minervini's original "50 above 150 above 200" ordering.

## Relative Strength is universe-relative, not index-relative

Minervini's RS Rating is normally computed against the broader market index. We don't yet
have a reliable scrapeable source for historical NEPSE index values, so relative strength
here is computed by ranking each stock's trailing return against every other scraped equity
in the universe instead. Directionally similar, but not identical to an index-relative
RS Rating.

## Universe

Only ordinary equity shares are screened. Mutual funds, corporate debentures/bonds,
preference shares, and promoter shares are excluded, based on each company's sector as
classified on sharesansar.com.

## Not investment advice

This is a mechanical screener over incomplete, unaudited, scraped data. It is a starting
point for further research, not a buy/sell signal.
