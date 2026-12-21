"""The companies (and funds) that FMP (Financial Modeling Prep) lists as delisted, on all exchanges, with the date of
each delisting. Source: FMP, via reference.delisted_companies.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-19: 13,183 rows from 2002-01-31 to 2026-12-30. It is not complete for the old years: 7,413 rows
are from 2025 and 2026, and only 38 are before 2016. The main repo reads the FMP list again each week and writes each
row of it. A row that is no longer in the FMP list stays: the rows of the first read (2026-07-13) are still there.

delisted_companies() gives the rows as the table stores them, with these rules:
- One row is one delisting: (symbol, delisted_date). A symbol can have 2 rows, because an exchange can give the symbol
  to a new company, or FMP gives 2 dates for one delisting (51 symbols, most of them outside the US).
- delisted_date can be in the future: FMP lists a delisting that a company announced (1 row on 2026-12-19).
- A symbol outside the US has a suffix for its exchange (for example "GV2O-L"). exchange is FMP's exchange name (for
  example NASDAQ, OTC, NYSE, LSE). company_name is None for 0 rows (2026-12-20). ipo_date is after delisted_date for
  9 rows, as FMP gives them.
"""
from __future__ import annotations

import datetime as dt

from arora_data._readers import _read
from arora_data.catalog import _Row

# One query for all the filters. Each call is a new unnamed statement, so Postgres plans it with the values: a NULL
# filter drops out, and the unique index on (symbol, delisted_date) serves a ticker.
_DELISTED_SQL = """
SELECT symbol, company_name, exchange, ipo_date, delisted_date
  FROM reference.delisted_companies
 WHERE ($1::text IS NULL OR symbol = $1)
   AND ($2::date IS NULL OR delisted_date >= $2)
   AND ($3::date IS NULL OR delisted_date <= $3)
 ORDER BY delisted_date, symbol
"""


class Delisting(_Row):
    """One delisting of one symbol."""

    symbol: str
    company_name: str | None
    exchange: str | None
    ipo_date: dt.date | None
    delisted_date: dt.date


async def delisted_companies(
    ticker: str | None = None, start: dt.date | None = None, end: dt.date | None = None
) -> list[Delisting]:
    """The delistings from start to end (both included; None is no limit), the oldest first. Source: FMP.

    ticker, for example "ABC" or "ABC-L" (any case and spacing; a dot is a dash), gives only the delistings of that
    symbol. A ticker with no delisting gives an empty list, not an error: most symbols are not delisted. A blank
    ticker, or a start after end, raises ValueError. end can be in the future: FMP lists announced delistings.
    """
    if ticker is not None and not (isinstance(ticker, str) and ticker.strip()):
        raise ValueError(f"{ticker!r} is not a ticker")
    if start is not None and end is not None and start > end:
        raise ValueError("start must be on or before end")
    key = ticker.strip().upper().replace(".", "-") if ticker is not None else None
    return [Delisting(**r) for r in await _read(_DELISTED_SQL, key, start, end)]
