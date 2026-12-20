"""The stock splits of each stock, as a ratio of new shares to old shares. Source: FMP, via market.stock_splits.

The table holds one row for each ticker and split date: 6,413 rows of 1,775 tickers on 2026-12-19, with dates from
1930-05-25 to 2026-12-21 (1 declared split after 2026-12-19). splits() gives the rows as the table stores them, with
these rules:
- numerator new shares for denominator old shares: AAPL 4:1 on 2020-08-31 is numerator 4, denominator 1. A reverse
  split has numerator < denominator (1,078 rows, for example BOLD 1:30 on 2026-12-21).
- FMP also lists some spin-offs as a split with a ratio near 1, for example HON 1011:1000 on 2018-10-28.
- The date is FMP's split date. 3 rows have a Sunday (for example HON 2018-10-28): the price change is on the next
  trading day.
- A ticker with no row gives []: the table has no list of the tickers that never split.
"""
from __future__ import annotations

import datetime as dt

from arora_data._readers import _check_range, _read, _ticker
from arora_data.catalog import _Row

# The unique index (ticker, date) serves this read.
_SPLITS_SQL = """
SELECT date, numerator, denominator
  FROM market.stock_splits
 WHERE ticker = $1 AND date >= $2 AND date <= $3
 ORDER BY date
"""


class Split(_Row):
    """One split of one stock: numerator new shares for denominator old shares."""

    ticker: str
    date: dt.date
    numerator: int
    denominator: int


async def splits(ticker: str, start: dt.date | None = None, end: dt.date | None = None) -> list[Split]:
    """The splits of one stock dated from start to end, oldest first. Source: FMP.

    ticker is the FMP ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). start and end
    are None for no limit: thus the default gives all the stored splits, also a declared split with a future date. A
    split gives numerator new shares for denominator old shares. A ticker with no stored split gives [], also a ticker
    that is not stored.
    """
    start, end = start or dt.date.min, end or dt.date.max
    _check_range(start, end)
    key = _ticker(ticker) or ""
    return [Split(ticker=key, **r) for r in await _read(_SPLITS_SQL, key, start, end)]
