"""Earnings-call transcripts: the full text of each call of a company, by fiscal year and quarter. Source: FMP, via
transcripts.earnings_calls. The terms of FMP do not allow publishing the text: internal use only.

The table on 2026-12-19: 124,541 calls of 2,624 symbols, with call dates from 2001-01-24. The main repo loaded the
table once, on 2026-07-13, and no job reads FMP again, thus the later calls are missing (the latest call of a large
company is from about April 2026). transcripts_series() gives each symbol with its number of calls and its first and
latest call dates. 1,022 of 3,551 active tickers have no call (Coverage proof of 2026-12-20, G2): transcripts() raises
ValueError for them.

The functions give the rows as the table stores them. These are faults of the stored data (findings for Coverage):
- 129 (symbol, call_date) pairs have 2 or more calls (2026-12-22, after the main repo corrected the wrong call
  dates). One of the dates or fiscal labels can be wrong.
- 5 calls have a call date 2 or more calendar years from their fiscal year label (2026-12-22).
- symbol is the FMP symbol: a class of shares has a dash ("BF-B"). The table has no CIK.
"""
from __future__ import annotations

import datetime as dt

from arora_data import _readers
from arora_data.catalog import _Row
from arora_data.dates import today_et

# A full read of the table rows, not of their text: the text is in TOAST, thus the read is about 50 ms.
_SERIES_SQL = """
SELECT symbol, count(*) AS calls, min(call_date) AS first_date, max(call_date) AS latest_date
  FROM transcripts.earnings_calls
 GROUP BY symbol
 ORDER BY symbol
"""

_SYMBOL_SQL = "SELECT EXISTS (SELECT 1 FROM transcripts.earnings_calls WHERE symbol = $1) AS found"

# The start filter is off when $2 is NULL. idx_earnings_calls_symbol_date gives the rows of one symbol.
_CALLS_SQL = """
SELECT symbol, fiscal_year, fiscal_quarter, call_date, content
  FROM transcripts.earnings_calls
 WHERE symbol = $1 AND ($2::date IS NULL OR call_date >= $2) AND call_date <= $3
 ORDER BY call_date, fiscal_year, fiscal_quarter
"""


class TranscriptsSeries(_Row):
    """One symbol, with its number of calls and its first and latest call dates."""

    symbol: str
    calls: int
    first_date: dt.date | None
    latest_date: dt.date | None


class Transcript(_Row):
    """One earnings call of one company: its fiscal period, its date and its full text."""

    symbol: str
    fiscal_year: int
    fiscal_quarter: int
    call_date: dt.date | None
    content: str


async def _stored() -> list[dict]:
    return await _readers._read(_SERIES_SQL)


async def _has_symbol(symbol: str) -> bool:
    return (await _readers._read(_SYMBOL_SQL, symbol))[0]["found"]


async def _calls(symbol: str, start: dt.date | None, end: dt.date) -> list[dict]:
    return await _readers._read(_CALLS_SQL, symbol, start, end)


async def transcripts_series() -> list[TranscriptsSeries]:
    """Each symbol with its number of calls and its first and latest call dates. Source: FMP, via
    transcripts.earnings_calls."""
    return [TranscriptsSeries(**r) for r in await _stored()]


async def transcripts(symbol: str, start: dt.date | None = None, end: dt.date | None = None) -> list[Transcript]:
    """The earnings calls of one symbol from start (default: its first call) to end (default: today in US/Eastern),
    oldest first, each with its full text. Source: FMP.

    symbol is a symbol from transcripts_series(), in any case and spacing; "BF.B" is "BF-B". Calls on the same date
    come in the order of their fiscal year and quarter. An unknown symbol, or a start after the end, raises ValueError.
    """
    end = end or today_et()
    if start is not None:
        _readers._check_range(start, end)
    key = _readers._ticker(symbol)
    if not key or not await _has_symbol(key):
        raise ValueError(f"{symbol!r} is not a stored symbol: transcripts_series() gives the symbols")
    return [Transcript(**r) for r in await _calls(key, start, end)]
