"""The enterprise value of each company at the end of each fiscal year, with its parts. Source: FMP, via
market.enterprise_values.

The table holds one row for each ticker and date: 33,515 rows of 3,666 tickers on 2026-12-19, with dates from
2006-12-31 to 2026-11-30. enterprise_values() gives the rows as the table stores them, with these rules:
- date is the end of the fiscal year (for a 52-53 week year, for example the last Saturday of a month). Most tickers
  have one row for each year, about 10 years. A ticker that changed its fiscal year end has 2 rows in that year (1,182
  rows more than ticker-years).
- stock_price and number_of_shares are adjusted for the splits up to the last write of the table: after a later 4:1
  split, an old price is the raw close divided by 4. stock_price is usually the split-adjusted close of the last
  trading day on or before date (162 of a sample of 181 rows, 2026-12-19), but not always, and for some companies
  never (for example a company with its fiscal year end in January).
- enterprise_value = market_capitalization - minus_cash + add_total_debt, to 1 dollar (FMP rounds). minus_cash is the
  cash that FMP subtracts. 17 rows have a negative minus_cash or add_total_debt.
- market_capitalization is FMP's value. It does not always equal stock_price x number_of_shares: 647 rows differ by
  more than 1 %, for example companies with more than one share class.
- enterprise_value is negative when the cash is more than the market capitalization plus the debt (518 rows).
- A ticker with no row gives []: the table has no list of the tickers that FMP does not cover.
- All the amounts, stock_price too, are in the currency of the company's financial statements on that date.
  key_metrics() of the same ticker and date gives it as reported_currency. A company that changed its currency has rows
  in 2 currencies. Coverage tested the 522 rows with statements in another currency than USD (2026-12-22): 503 rows
  agree, 6 rows (all of 1 ticker) are in USD under a CAD label, and 13 rows agree with neither currency.
- No quote argument: the table stores no currency.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data._readers import _check_range, _read, _ticker
from arora_data.catalog import _Row

# The unique index (ticker, date) serves this read.
_ENTERPRISE_VALUES_SQL = """
SELECT date, stock_price, number_of_shares, market_capitalization, minus_cash, add_total_debt, enterprise_value
  FROM market.enterprise_values
 WHERE ticker = $1 AND date >= $2 AND date <= $3
 ORDER BY date
"""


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


async def enterprise_values(ticker: str, start: dt.date | None = None,
                            end: dt.date | None = None) -> list[EnterpriseValue]:
    """The enterprise value of one company at each fiscal year end from start to end, oldest first. Source: FMP.

    ticker is the FMP ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). start and end
    are None for no limit: thus the default gives all the stored years. enterprise_value = market_capitalization -
    minus_cash + add_total_debt. stock_price and number_of_shares are split-adjusted. A ticker with no stored row
    gives [], also a ticker that is not stored.
    """
    start, end = start or dt.date.min, end or dt.date.max
    _check_range(start, end)
    key = _ticker(ticker) or ""
    return [EnterpriseValue(ticker=key, **r) for r in await _read(_ENTERPRISE_VALUES_SQL, key, start, end)]
