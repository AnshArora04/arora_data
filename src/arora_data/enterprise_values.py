"""The enterprise value of each company at the end of each fiscal year, with its parts. Source: FMP, via
market.enterprise_values.

The table holds one row for each ticker, period ("annual" or "quarterly") and date. enterprise_values() gives only the
annual rows: 74,878 rows of 3,688 tickers on 2026-12-28, with dates from 1983-07-31 to 2026-11-30. It gives them as the
table stores them, with these rules:
- date is the end of the fiscal year (for a 52-53 week year, for example the last Saturday of a month). Most tickers
  have one row for each year. The first year is different for each ticker: half of the tickers have 17 years or more,
  and the longest history is 44 years. A few tickers have 2 rows in one calendar year. Rows 1 to 7 days apart
  are one fiscal year stored two times (FMP corrected its date; 17 pairs of 10 tickers); the others mostly come from a
  change of the fiscal year end.
- 290 rows of 119 tickers have a date that no annual income statement of the ticker has. 63 of them also have no
  key_metrics() row, thus no known currency.
- stock_price and number_of_shares are adjusted for the splits up to the last write of the table (but see the WARNING
  below): after a later 4:1 split, an old price is the raw close divided by 4. stock_price is usually the split-adjusted
  close of the last trading day on or before date (162 of a sample of 181 rows, 2026-12-19), but not always, and for
  some companies never (for example a company with its fiscal year end in January).
- enterprise_value = market_capitalization - minus_cash + add_total_debt, to 1 dollar (FMP rounds). minus_cash is the
  cash that FMP subtracts. 49 rows have a negative minus_cash or add_total_debt.
- market_capitalization is FMP's value. It does not always equal stock_price x number_of_shares: 1,049 rows differ by
  more than 1 %, for example companies with more than one share class.
- A row of a note, preferred share, warrant or unit has the price, the shares and the market cap of its parent company,
  not of the security.
- WARNING: for a company with a spin-off, a special dividend or a split, FMP often changed the older prices and not the
  shares. Then market_capitalization and enterprise_value are wrong before that event, for spin-offs too low: about
  3,800 annual rows of 249 tickers (2026-12-28), some of them of 2025. stock_price has these changes too: it is not
  always the close adjusted for splits only.
- enterprise_value is negative when the cash is more than the market capitalization plus the debt (1,003 rows).
- A ticker with no row gives []: the table has no list of the tickers that FMP does not cover.
- All the amounts, stock_price too, are in the currency of the company's financial statements on that date.
  key_metrics() of the same ticker and date gives it as reported_currency. A company that changed its currency has rows
  in 2 currencies. A test of stock_price against the USD close and the rate of the day (2026-12-28) had 803 rows with
  statements in another currency than USD: 781 agree to 3 %, 6 (all of 1 ticker) are in USD under a CAD label, and 16
  agree with neither currency. 704 more such rows have no USD close or no rate to test.

With quote (a currency that forex() can price), the 5 amounts (all the fields but number_of_shares) are in quote: the
stored amount times forex(currency, quote) at the close of date, or of the latest earlier day, for at most 7 days;
quote_date names that day. The table stores no currency: it is the reported_currency of key_metrics() for the same
ticker and date. A row already in quote stays as stored. These rows keep no amounts, and the call gives a warning:
- a row with no key_metrics() row of the same date (63 rows of 38 tickers on 2026-12-28), or with 2
  currencies there (none on 2026-12-28);
- a row whose stock_price equals the USD close of its date (to 0.1 %) under another currency: its amounts are in USD
  (the 6 rows above, and no other row on 2026-12-28);
- a row with no rate in the 7 days up to date.
The 16 tested rows above that agree with neither currency are converted from reported_currency with no warning: their
amounts in quote can be wrong.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data import _fxconv
from arora_data._readers import _check_range, _read, _ticker
from arora_data.catalog import _Row

# The unique index (ticker, period, date) serves this read.
_ENTERPRISE_VALUES_SQL = """
SELECT date, stock_price, number_of_shares, market_capitalization, minus_cash, add_total_debt, enterprise_value
  FROM market.enterprise_values
 WHERE ticker = $1 AND period = 'annual' AND date >= $2 AND date <= $3
 ORDER BY date
"""

# For a quote only (key_metrics() reads it too): the price and currency of each row, and the USD close (split-adjusted,
# as stock_price) on or before its date. key_metrics can have 2 fiscal years on one date (10 pairs on
# 2026-12-26), thus an aggregate and not a join; 2 different currencies give NULL.
_CURRENCY_SQL = """
SELECT e.date, e.stock_price,
       (SELECT CASE WHEN min(k.reported_currency) = max(k.reported_currency) THEN max(k.reported_currency) END
          FROM fundamentals.key_metrics k
         WHERE k.ticker = e.ticker AND k.period = 'annual' AND k.date = e.date) AS currency,
       (SELECT p.close * p.split_factor FROM market.daily_prices p
         WHERE p.ticker = e.ticker AND p.region = 'us' AND p.currency = 'USD' AND p.date <= e.date AND p.date > e.date - 8
         ORDER BY p.date DESC LIMIT 1) AS usd_close
  FROM market.enterprise_values e
 WHERE e.ticker = $1 AND e.period = 'annual' AND e.date >= $2 AND e.date <= $3
"""
_SAME = Decimal("0.001")  # a stock_price this near the USD close is the USD close
_AMOUNTS = _fxconv.Amounts(
    ("stock_price", "market_capitalization", "minus_cash", "add_total_debt", "enterprise_value"), currency="currency",
    unknown="have no known currency (no key_metrics() row or 2 currencies on their date, or a USD price under another "
            "currency)")


class EnterpriseValue(_Row):
    """The enterprise value of one company at the end of one fiscal year, with its parts."""

    ticker: str
    date: dt.date
    stock_price: Decimal | None
    number_of_shares: int | None
    market_capitalization: Decimal | None
    minus_cash: Decimal | None
    add_total_debt: Decimal | None
    enterprise_value: Decimal | None
    quote: str | None = None  # None: the stored amounts
    quote_date: dt.date | None = None


def _currency(price: Decimal | None, currency: str | None, usd_close: Decimal | None) -> str | None:
    """currency, or None when price is the USD close under another currency (see the module text)."""
    if currency != "USD" and price and usd_close and abs(price / usd_close - 1) < _SAME:
        return None
    return currency


async def enterprise_values(ticker: str, start: dt.date | None = None, end: dt.date | None = None,
                            quote: str | None = None) -> list[EnterpriseValue]:
    """The enterprise value of one company at each fiscal year end from start to end, oldest first. Source: FMP.

    ticker is the FMP ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). start and end
    are None for no limit: thus the default gives all the stored years. enterprise_value = market_capitalization -
    minus_cash + add_total_debt. stock_price and number_of_shares are split-adjusted. A ticker with no stored row
    gives [], also a ticker that is not stored.
    quote is None (the stored amounts) or a currency that forex() can price, such as "EUR": the amounts are then in
    quote, and a row with no known currency or no rate has no amounts (a warning; see the module text). Another quote
    raises ValueError before the read.
    """
    start, end = start or dt.date.min, end or dt.date.max
    _check_range(start, end)
    quote = await _fxconv.check_quote(quote, "amounts")
    key = _ticker(ticker) or ""
    rows = await _read(_ENTERPRISE_VALUES_SQL, key, start, end)
    if quote is not None and rows:
        found = {c["date"]: _currency(c["stock_price"], c["currency"], c["usd_close"])
                 for c in await _read(_CURRENCY_SQL, key, start, end)}
        rows = await _fxconv.in_quote([{**r, "currency": found.get(r["date"])} for r in rows], quote, _AMOUNTS,
                                      f"enterprise values of {key}")
        rows = [{k: v for k, v in r.items() if k != "currency"} for r in rows]
    return [EnterpriseValue(ticker=key, **r) for r in rows]
