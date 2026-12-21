"""The ticker symbol changes that FMP (Financial Modeling Prep) lists: the old symbol, the new symbol and the date of
the change. Source: FMP, via reference.symbol_changes.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-19: 403 changes from 2026-02-19 to 2026-12-16. FMP gives only the recent changes, and the main
repo started to keep them on 2026-05-31 (its first read), thus the table has no older changes. The main repo reads the
FMP list again from time to time and adds the new changes.

symbol_changes() gives the rows as the table stores them, with these rules:
- One row is one change: (old_symbol, change_date). A symbol can change 2 times (FMP can give 2 new symbols for
  one old symbol, on 2 dates), and a chain (A to B, then B to C) is 2 rows: 30 rows
  on 2026-12-19. Call symbol_changes() for each symbol to follow a chain.
- 2 rows have the same old and new symbol, as FMP gives them.
- company_name is FMP's name of the security, not always of the common share: 47 rows are warrants, units or rights
  (their symbol ends in W, U or R), and a share class can change to the symbol of the common share.
"""
from __future__ import annotations

import datetime as dt

from arora_data._readers import _read
from arora_data.catalog import _Row

# One query with and without a ticker. Each call is a new unnamed statement, so Postgres plans it with the value: a
# ticker reads the indexes on old_symbol and new_symbol, NULL drops the filter.
_CHANGES_SQL = """
SELECT old_symbol, new_symbol, change_date, company_name
  FROM reference.symbol_changes
 WHERE ($1::text IS NULL OR old_symbol = $1 OR new_symbol = $1)
 ORDER BY change_date, old_symbol
"""


class SymbolChange(_Row):
    """One change of a ticker symbol."""

    old_symbol: str
    new_symbol: str
    change_date: dt.date
    company_name: str | None


async def symbol_changes(ticker: str | None = None) -> list[SymbolChange]:
    """The symbol changes, the oldest first. Source: FMP.

    ticker, for example "ABC" or "ABCW" (any case and spacing; a dot is a dash), gives only the changes in which it is
    the old or the new symbol. A ticker with no change gives an empty list, not an error. A blank ticker raises
    ValueError.
    """
    if ticker is not None and not (isinstance(ticker, str) and ticker.strip()):
        raise ValueError(f"{ticker!r} is not a ticker")
    key = ticker.strip().upper().replace(".", "-") if ticker is not None else None
    return [SymbolChange(**r) for r in await _read(_CHANGES_SQL, key)]
