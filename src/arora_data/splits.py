"""The stock splits of each stock, as a ratio of new shares to old shares. Source: FMP, via market.stock_splits.

The table holds one row for each ticker and split date: 6,602 rows of 1,926 tickers on 2026-12-22, with dates from
1930-05-25 to 2026-12-21 (a declared split has a future date). splits() gives the rows as the table stores them, with
these rules:
- numerator new shares for denominator old shares: a 4:1 split is numerator 4, denominator 1. A reverse split has
  numerator < denominator (1,109 rows, for example 1:30).
- FMP also lists many spin-offs as a split, for example 1250:1000 (made up). The ratio is then the change of the price,
  not of the number of shares: a holder has the same number of shares after a spin-off. No column marks these rows. A
  ratio with large numbers is often a spin-off, but it can also be a stock dividend.
- A few listed splits did not happen, and a few are in the list two times, on two days that are near.
- The date is FMP's split date. 3 rows have a Sunday: the price change is on the next trading day.
- A ticker with no row gives []: the table has no list of the tickers that never split.
"""
from __future__ import annotations

import datetime as dt

from arora_data._readers import _check_range, _read, _ticker, _tickers
from arora_data.catalog import _Row

# The unique index (ticker, date) serves this read.
_SPLITS_SQL = """
SELECT ticker, date, numerator, denominator
  FROM market.stock_splits
 WHERE ticker = ANY($1) AND date >= $2 AND date <= $3
 ORDER BY ticker, date
"""


class Split(_Row):
    """One split of one stock: numerator new shares for denominator old shares."""

    ticker: str
    date: dt.date
    numerator: int
    denominator: int


async def splits(ticker: str | list[str], start: dt.date | None = None, end: dt.date | None = None) -> list[Split]:
    """The splits of one or more stocks dated from start to end, oldest first. Source: FMP.

    ticker is the FMP ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). start and end
    are None for no limit: thus the default gives all the stored splits, also a declared split with a future date. A
    split gives numerator new shares for denominator old shares. A ticker with no stored split gives [], also a ticker
    that is not stored.

    ticker can also be a list of tickers: one query reads them all. The result is one flat list, sorted by ticker and
    then by date. A ticker of the list with no stored split gives no rows and no warning, also an unknown ticker: the
    table cannot show the difference. Another collection (a tuple, a set, a table column) raises TypeError.
    """
    start, end = start or dt.date.min, end or dt.date.max
    _check_range(start, end)
    keys = [_ticker(t) or "" for t in _tickers(ticker)]
    return [Split(**r) for r in await _read(_SPLITS_SQL, keys, start, end)]
