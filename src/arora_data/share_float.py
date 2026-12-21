"""The free float and the shares outstanding of a stock, one value for each date of an FMP read. Source: FMP (Financial
Modeling Prep), via reference.share_float.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-19: about 1.1M rows, one for each symbol and date. It is not only the platform's universe: the
main repo reads FMP's list of all symbols (about 48,000 each week, US and other exchanges, for example "5EA-DE"),
once a week since 2026-06. A few symbols have older single rows (the oldest date is 1999-04-20). Thus a ticker has
about one row each week since 2026-06 (about 26 rows on 2026-12-19). The date is the date that FMP
gives for the value, not the date of the read.

share_float() gives the rows as the table stores them:
- free_float_pct is a percent (75.5 is 75.5 %), not a fraction.
- float_shares and outstanding_shares are numbers of shares. FMP can change them from one week to the next with no
  corporate action (for example a free float above 80 % in one week and below 1 % in the next). The function does
  not correct them.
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
    today in US/Eastern), oldest first. Source: FMP.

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
