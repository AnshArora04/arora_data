"""The free float and the shares outstanding of a stock, one value for each date of an FMP read. Source: FMP (Financial
Modeling Prep), via reference.share_float.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-28: about 1.3M rows, one for each symbol and date. It is not only the platform's universe: the
main repo reads FMP's list of all symbols (about 48,000 each week, US and other exchanges, for example "5EA-DE"),
once a week since 2026-06. A few symbols have older single rows (the oldest date is 1999-04-20). The date is the date
that FMP gives for the value, not the date of the read.

A ticker can have holes of many weeks. Until 2026-12-19 the read stopped before the end of FMP's list, and the order of
the list changes. Of the 3,636 active US stocks, 1,972 have 24 to 29 rows, but about 1,470 have fewer than 15, and
1,527 have no row from 2026-10-17 to 2026-12-18. FMP gives no history, thus these weeks cannot be read again. Since
2026-12-20 the read takes the full list.

share_float() gives the rows as the table stores them:
- free_float_pct is a percent (75.5 is 75.5 %), not a fraction.
- A free_float_pct of 0 means that FMP has no float, not that no share trades: ETFs (rows to October 2026), notes and
  preferred shares. For most ETFs it is None now.
- float_shares can be larger than outstanding_shares (789 rows of the active tickers on 2026-12-28).
- float_shares and outstanding_shares are numbers of shares. FMP can change them from one week to the next with no
  corporate action (for example a free float above 80 % in one week and below 1 % in the next). For a company with 2
  share classes, FMP can give one class the float of the other. The function does not correct them.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data._readers import _check_range, _read, _ticker
from arora_data.catalog import _Row
from arora_data.dates import today_et

# reference.share_float is large (1.1M rows): read it only through its unique index on (symbol, date).
_FLOAT_SQL = """
SELECT symbol AS ticker, date, free_float_pct, float_shares, outstanding_shares
  FROM reference.share_float
 WHERE symbol = $1 AND date >= $2 AND date <= $3
 ORDER BY date
"""

_KNOWN_SQL = "SELECT EXISTS (SELECT 1 FROM reference.share_float WHERE symbol = $1) AS found"


class ShareFloat(_Row):
    """The free float and the shares outstanding of one ticker on one date, as FMP gave them."""

    ticker: str
    date: dt.date
    free_float_pct: Decimal | None
    float_shares: Decimal | None
    outstanding_shares: Decimal | None


async def share_float(ticker: str, start: dt.date | None = None, end: dt.date | None = None) -> list[ShareFloat]:
    """The free float and the shares outstanding of one ticker, from start (default: the first row) to end (default:
    today in US/Eastern), oldest first. Source: FMP. Weeks before 2026-12-20 can be missing (see the module text).

    ticker is an FMP symbol, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). A ticker that
    the table does not have raises ValueError. A ticker with no row from start to end gives an empty list.
    """
    end = end or today_et()
    start = start or dt.date.min
    _check_range(start, end)
    key = _ticker(ticker)
    rows = await _read(_FLOAT_SQL, key, start, end) if key else []
    if not rows and (not key or not (await _read(_KNOWN_SQL, key))[0]["found"]):
        raise ValueError(f"{ticker!r} is not a ticker of reference.share_float")
    return [ShareFloat(**r) for r in rows]
