"""The dividends of each stock: their dates, the amount per share and FMP's frequency label. Source: FMP, via
market.dividends.

The table holds one row for each ticker and ex-dividend date: 193,761 rows of 2,530 tickers on 2026-12-22, with
ex-dates from 1970-01-19 to 2027-12-15. 610 rows have an ex-date after 2026-12-22: these are declared dividends.
dividends() gives the rows as the table stores them, with these rules:
- dividend is the amount per share on the ex-date, before any later split. adj_dividend is that amount adjusted for
  the splits after the ex-date, as FMP gives it. Thus a dividend of 0.80 before a 4:1 split has adj_dividend 0.20
  (made-up values). After a reverse split adj_dividend is larger. adj_dividend changes after each new split. It is
  None in 2 rows. For some tickers FMP uses another split list than market.stock_splits: then adj_dividend is not
  dividend divided by the later ratios of splits() (up to 2.5 times, Coverage proof of 2026-12-20).
- In 189 ETF rows with an ex-date before a split, FMP's dividend is already split-adjusted (it equals adj_dividend),
  thus it is not the amount that the fund paid (Coverage re-proof of 2026-12-21, D1; a fix at load is open).
- record_date, payment_date and declaration_date can be None (11,925, 11,504 and 33,216 rows on 2026-12-22).
- yield_pct is FMP's dividend yield in percent (1.0 is 1 %). It is None in 442 rows. Special dividends give very
  high values: 18 rows are above 100.
- frequency is FMP's label, for example Quarterly (155,250 rows), Monthly, Semi-Annual, Annual, Weekly, Special or
  Irregular. It is None in 458 rows.
- A ticker with no row gives []: the table has no list of the tickers that pay no dividend.
- A company can pay 2 dividends with one ex-date (for example a regular and a special one). The key of the table is
  (ticker, ex_date), thus only the last one that FMP sends stays: about 1,633 rows of 452 tickers are missing (DV1,
  2026-12-22; the fix in the main repo is open). A sum of the dividends of such a company is too low.
- The amount of an ADR is probably the gross amount, before the fee of the depositary bank.
- The table stores no currency for the amounts. It is usually the currency of the US listing (USD), but the rows of 1
  tested ticker from before its US listing are in EUR (Coverage proof of 2026-12-22).

With quote (a currency that forex() can price), dividend and adj_dividend are in quote: the stored amount times
forex(currency, quote) at the close of ex_date, or of the latest earlier day, for at most 7 days; quote_date names that
day. The currency is the currency of the stored bar of the ex-date (also when stock() does not give its prices), but only when
the price shows the dividend: the step of total_return_factor on that day must be half of dividend or more. yield_pct
stays as stored. These rows keep no amounts, and the call gives a warning:
- a dividend with no bar on its ex-date (a declared dividend, or a history that starts later);
- a dividend with no such step. Its currency is not known: the bar can be of another company that had the ticker.
  Prices are in cents, thus a very small dividend can have no step too. On 2026-12-22, 38 of 3,638 sampled rows fail
  the test, 27 of them below 0.25 % of the price (reports/functions_reuse_2026-12-22/dividend_step_sample.py);
- a row with no rate in the 7 days up to ex_date.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data import _fxconv
from arora_data._readers import _check_range, _read, _ticker
from arora_data.catalog import _Row

# The unique index (ticker, ex_date) serves this read.
_DIVIDENDS_SQL = """
SELECT ex_date, record_date, payment_date, declaration_date, dividend, adj_dividend, yield_pct, frequency
  FROM market.dividends
 WHERE ticker = $1 AND ex_date >= $2 AND ex_date <= $3
 ORDER BY ex_date
"""

# For a quote only: the currency of the bar of each ex-date, and the dividend that the price series shows on that day
# (the close before it, in the shares of the ex-date, times the step of total_return_factor).
_STEP_SQL = """
SELECT v.ex_date, x.currency,
       b.close * b.split_factor / x.split_factor * (1 - b.total_return_factor / x.total_return_factor) AS step
  FROM market.dividends v
 CROSS JOIN LATERAL (
       SELECT currency, nullif(split_factor, 0) AS split_factor, nullif(total_return_factor, 0) AS total_return_factor
         FROM market.daily_prices p
        WHERE p.ticker = v.ticker AND p.region = 'us' AND p.date = v.ex_date) x
 CROSS JOIN LATERAL (
       SELECT close, split_factor, total_return_factor
         FROM market.daily_prices p
        WHERE p.ticker = v.ticker AND p.region = 'us' AND p.date < v.ex_date AND p.date > v.ex_date - 10
        ORDER BY p.date DESC LIMIT 1) b
 WHERE v.ticker = $1 AND v.ex_date >= $2 AND v.ex_date <= $3
"""
_AMOUNTS = _fxconv.Amounts(("dividend", "adj_dividend"), currency="currency", day="ex_date", until="ex_date",
                           unknown="have no known currency (no bar on their ex_date, or no price step that shows them)")


class Dividend(_Row):
    """One dividend of one stock."""

    ticker: str
    ex_date: dt.date
    record_date: dt.date | None
    payment_date: dt.date | None
    declaration_date: dt.date | None
    dividend: Decimal | None  # None only with a quote
    adj_dividend: Decimal | None
    yield_pct: Decimal | None
    frequency: str | None
    quote: str | None = None  # None: the stored amounts
    quote_date: dt.date | None = None


async def dividends(ticker: str, start: dt.date | None = None, end: dt.date | None = None,
                    quote: str | None = None) -> list[Dividend]:
    """The dividends of one stock with an ex-date from start to end, oldest first. Source: FMP.

    ticker is the FMP ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). start and end
    are None for no limit: thus the default gives all the stored dividends, also the declared dividends with a future
    ex-date. dividend is the amount on the ex-date; adj_dividend is adjusted for the later splits. A ticker with no
    stored dividend gives [], also a ticker that is not stored.
    quote is None (the stored amounts) or a currency that forex() can price, such as "EUR": dividend and adj_dividend
    are then in quote, and a row with no known currency or no rate has no amounts (a warning; see the module text).
    Another quote raises ValueError before the read.
    """
    start, end = start or dt.date.min, end or dt.date.max
    _check_range(start, end)
    quote = await _fxconv.check_quote(quote, "amounts")
    key = _ticker(ticker) or ""
    rows = await _read(_DIVIDENDS_SQL, key, start, end)
    if quote is not None and rows:
        bars = {b["ex_date"]: b for b in await _read(_STEP_SQL, key, start, end) if b["step"] is not None}
        rows = [{**r, "currency": bar["currency"] if (bar := bars.get(r["ex_date"])) and bar["step"] * 2 >= r["dividend"]
                 else None} for r in rows]
        rows = await _fxconv.in_quote(rows, quote, _AMOUNTS, f"dividends of {key}")
        rows = [{k: v for k, v in r.items() if k != "currency"} for r in rows]
    return [Dividend(ticker=key, **r) for r in rows]
