"""The daily valuation ratios of each stock: P/E, PEG, P/B, P/S, EV/EBITDA and EV/revenue, with the enterprise value
and the market cap. Source: FMP, via market.valuation_snapshots.

The table holds one row for each ticker and trading day: 401,017 rows of 3,699 tickers on 2026-12-19, with dates from
2026-04-10 to 2026-12-18. valuation() gives the rows as the table stores them, with these rules:
- The main repo reads FMP's current ratios each night. It started on 2026-04-10, and it has all the trading days only
  from 2026-07-30, except 2026-08-06 (no row), and 2026-08-04 and 2026-08-05 are partial (2,747 and 5 rows, against
  about 3,100 on the other days). April has 2 days, May 12, June 18 and July 8. There is no older history.
- date is the trading day of the close that the ratios use (MARKET-CLEAN c1, 2026-12). Before c1 the rows had the day
  of the read; the main repo moved them to the trading day.
- A ratio is None when FMP gives 0 or a value above 10,000 or below -10,000. A negative ratio is kept: it is real, for
  example the P/E of a company with a loss (95,200 rows). trailing_pe is None in 111,793 rows and peg_ratio in 134,154.
- enterprise_value and market_cap are FMP's values of that day. They are None in 197 and 229 rows.
- A ticker with no row gives []: the table has no list of the tickers that FMP does not cover.
- market_cap is in the currency of the company's financial statements, not in USD, when the two differ: 75 of 94 such
  companies agree within 2 %, and 0 agree with USD (Coverage proof of 2026-12-22). enterprise_value was not tested. Do
  not compare the two amounts across companies before you check reported_currency of income_statements().
- No quote argument: the table stores no currency for enterprise_value and market_cap.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data._readers import _check_range, _read, _ticker
from arora_data.catalog import _Row

# The unique index (ticker, date) serves this read.
_VALUATION_SQL = """
SELECT date, trailing_pe, peg_ratio, price_to_book, price_to_sales, ev_to_ebitda, ev_to_revenue, enterprise_value,
       market_cap
  FROM market.valuation_snapshots
 WHERE ticker = $1 AND date >= $2 AND date <= $3
 ORDER BY date
"""


class Valuation(_Row):
    """The valuation ratios of one stock on one trading day."""

    ticker: str
    date: dt.date
    trailing_pe: Decimal | None
    peg_ratio: Decimal | None
    price_to_book: Decimal | None
    price_to_sales: Decimal | None
    ev_to_ebitda: Decimal | None
    ev_to_revenue: Decimal | None
    enterprise_value: Decimal | None
    market_cap: Decimal | None


async def valuation(ticker: str, start: dt.date | None = None, end: dt.date | None = None) -> list[Valuation]:
    """The daily valuation ratios of one stock from start to end, oldest first. Source: FMP.

    ticker is the FMP ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). start and end
    are None for no limit: thus the default gives all the stored days (from 2026-04-10). A ratio is None when FMP gives
    no usable value; a negative ratio is kept. A ticker with no stored row gives [], also a ticker that is not stored.
    """
    start, end = start or dt.date.min, end or dt.date.max
    _check_range(start, end)
    key = _ticker(ticker) or ""
    return [Valuation(ticker=key, **r) for r in await _read(_VALUATION_SQL, key, start, end)]
