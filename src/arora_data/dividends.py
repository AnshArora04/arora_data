"""The dividends of each stock: their dates, the amount per share and FMP's frequency label. Source: FMP, via
market.dividends.

The table holds one row for each ticker and ex-dividend date: 155,309 rows of 2,047 tickers on 2026-12-19, with
ex-dates from 1970-01-19 to 2027-10-14. 533 rows have an ex-date after 2026-12-19: these are declared dividends.
dividends() gives the rows as the table stores them, with these rules:
- dividend is the amount per share on the ex-date, before any later split. adj_dividend is that amount adjusted for
  the splits after the ex-date, as FMP gives it. Thus AAPL paid 0.82 on 2020-08-07 (adj_dividend 0.205, after its 4:1
  split on 2020-08-31). After a reverse split adj_dividend is larger (GYRE 0.24 on 2023-01-13, adj_dividend 3.6).
  adj_dividend changes after each new split. It is None in 2 rows (PAVS 2020-08-07, SHIP 2008-04-07). For some
  tickers FMP uses another split list than market.stock_splits: for TR, adj_dividend is not dividend divided by the
  later ratios of splits() in 138 of 170 rows (up to 2.5 times, Coverage proof of 2026-12-20).
- record_date, payment_date and declaration_date can be None (10,186, 9,756 and 22,992 rows on 2026-12-19).
- yield_pct is FMP's dividend yield in percent (1.0 is 1 %). It is None in 441 rows. Special dividends give very
  high values: 18 rows are above 100 (for example a special dividend of RLYB on 2026-11-23).
- frequency is FMP's label, for example Quarterly (141,064 rows), Monthly, Semi-Annual, Annual, Weekly, Special or
  Irregular. It is None in 336 rows.
- A ticker with no row gives []: the table has no list of the tickers that pay no dividend.
- No quote argument: the table stores no currency for the amounts.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data._readers import _check_range, _read, _ticker
from arora_data.catalog import _Row

# The unique index (ticker, ex_date) serves this read.
_DIVIDENDS_SQL = """
SELECT ex_date, record_date, payment_date, declaration_date, dividend, adj_dividend, yield_pct, frequency
  FROM market.dividends
 WHERE ticker = $1 AND ex_date >= $2 AND ex_date <= $3
 ORDER BY ex_date
"""


class Dividend(_Row):
    """One dividend of one stock."""

    ticker: str
    ex_date: dt.date
    record_date: dt.date | None
    payment_date: dt.date | None
    declaration_date: dt.date | None
    dividend: Decimal
    adj_dividend: Decimal | None
    yield_pct: Decimal | None
    frequency: str | None


async def dividends(ticker: str, start: dt.date | None = None, end: dt.date | None = None) -> list[Dividend]:
    """The dividends of one stock with an ex-date from start to end, oldest first. Source: FMP.

    ticker is the FMP ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). start and end
    are None for no limit: thus the default gives all the stored dividends, also the declared dividends with a future
    ex-date. dividend is the amount on the ex-date; adj_dividend is adjusted for the later splits. A ticker with no
    stored dividend gives [], also a ticker that is not stored.
    """
    start, end = start or dt.date.min, end or dt.date.max
    _check_range(start, end)
    key = _ticker(ticker) or ""
    return [Dividend(ticker=key, **r) for r in await _read(_DIVIDENDS_SQL, key, start, end)]
