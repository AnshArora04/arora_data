"""The list of ETFs (exchange-traded funds) that FMP (Financial Modeling Prep) covers, on all exchanges, with the name
of each. Source: FMP, via reference.etfs.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-19: 17,738 ETFs, each with a name. It is the full FMP list, not the platform's universe: it has
ETFs of many exchanges outside the US, with a suffix for the exchange (for example "XNZE-L" or "DBXK-DE"). Every
symbol is upper case, with a dash and no dot. Each ETF is also in reference.stock_list. stock_list()
gives no ETFs.

The main repo reads the FMP list again from time to time (each date of a row is a Saturday) and writes each ETF of it.
It does not delete an ETF that leaves the FMP list, thus that row keeps the date of its last read: as_of gives that
date (US/Eastern). On 2026-12-19, 17,676 rows have as_of 2026-12-19, and 62 rows are older (2026-06-20 to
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
  FROM reference.etfs
 WHERE symbol = $1
"""

_LIST_SQL = """
SELECT symbol, name, ingested_at::date AS as_of
  FROM reference.etfs
 ORDER BY symbol
"""


class Etf(_Row):
    """One ETF of the FMP ETF list."""

    symbol: str
    name: str | None
    as_of: dt.date


async def etf_list(symbol: str | None = None) -> list[Etf]:
    """Each ETF of the FMP ETF list with its name, by symbol. Source: FMP.

    symbol, for example "SPY" or "XNZE-L" (any case and spacing; a dot is a dash), gives a list with only that ETF. A symbol that the table does not have raises ValueError. as_of is the date of the last read of the row: a row
    with an older as_of than the others left the FMP list.
    """
    if symbol is None:
        return [Etf(**r) for r in await _read(_LIST_SQL)]
    key = _ticker(symbol)
    rows = await _read(_SYMBOL_SQL, key) if key else []
    if not rows:
        raise ValueError(f"{symbol!r} is not a symbol of reference.etfs")
    return [Etf(**rows[0])]
