"""The list of stock symbols that FMP (Financial Modeling Prep) covers, on all exchanges, with the name of each. Source:
FMP, via reference.stock_list.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-19: 97,135 symbols, each with a name. It is the full FMP list, not the platform's universe: it
has symbols of many exchanges outside the US, with a suffix for the exchange (for example "0144-HK" or "CEPU-BA").
Every symbol is upper case, with a dash and no dot ("BRK-B"). The list has the ETFs too (etf_list() gives them).

The main repo reads the FMP list again from time to time (each date of a row is a Saturday) and writes each symbol of
it. It does not delete a symbol that leaves the FMP list, thus that row keeps the date of its last read: as_of gives
that date (US/Eastern). On 2026-12-19, 97,131 rows have as_of 2026-12-19, and 4 rows are older (2026-08-01 to
2026-12-12).
"""
from __future__ import annotations

import datetime as dt

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

# fetch() sets the time zone to US/Eastern, thus ingested_at::date is the Eastern date. The unique index on symbol
# serves _SYMBOL_SQL.
_SYMBOL_SQL = """
SELECT symbol, name, ingested_at::date AS as_of
  FROM reference.stock_list
 WHERE symbol = $1
"""

_LIST_SQL = """
SELECT symbol, name, ingested_at::date AS as_of
  FROM reference.stock_list
 ORDER BY symbol
"""


class Stock(_Row):
    """One symbol of the FMP stock list."""

    symbol: str
    name: str | None
    as_of: dt.date


async def stock_list(symbol: str | None = None) -> list[Stock]:
    """Each symbol of the FMP stock list with its name, by symbol. Source: FMP.

    symbol, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"), gives a list with only that
    symbol. A symbol that the table does not have raises ValueError. as_of is the date of the last read of the row: a
    row with an older as_of than the others left the FMP list.
    """
    if symbol is None:
        return [Stock(**r) for r in await _read(_LIST_SQL)]
    key = _ticker(symbol)
    rows = await _read(_SYMBOL_SQL, key) if key else []
    if not rows:
        raise ValueError(f"{symbol!r} is not a symbol of reference.stock_list")
    return [Stock(**rows[0])]
