"""Which symbols FMP (Financial Modeling Prep) lists as actively trading, with the dates on which the main repo first
and last saw each one in that list. Source: FMP, via reference.actively_trading_status.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-19: 75,665 symbols of all exchanges (for example "0LHL-L"), each with a name. Each symbol is
also in reference.stock_list. 72,284 are actively trading and 3,381 are not. The main repo reads the FMP list of
actively trading symbols again from time to time and writes each symbol of it:
- first_seen is the date (US/Eastern) of the first read that had the symbol. The table starts on 2026-06-17, thus
  first_seen is not the date of the listing: 26,309 symbols have 2026-06-17 and 42,205 have 2026-07-18.
- last_seen is the date of the last read that had the symbol. For an actively trading symbol it is the date of the
  last read (2026-12-19).
- A symbol that a read does not have stays in the table with is_actively_trading False. inactive_since is the date
  of that read (always after last_seen), else None. A later read does not change the row again.

A symbol that left the FMP list before 2026-06-17 is not in the table (for example a ticker delisted early in 2026;
delisted_companies() gives it).
"""
from __future__ import annotations

import datetime as dt

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

# fetch() sets the time zone to US/Eastern, thus a timestamp::date is the Eastern date. The unique index on symbol
# serves _SYMBOL_SQL.
_SYMBOL_SQL = """
SELECT symbol, name, is_actively_trading, first_seen_at::date AS first_seen, last_seen_at::date AS last_seen,
       CASE WHEN NOT is_actively_trading THEN ingested_at::date END AS inactive_since
  FROM reference.actively_trading_status
 WHERE symbol = $1
"""

_LIST_SQL = """
SELECT symbol, name, is_actively_trading, first_seen_at::date AS first_seen, last_seen_at::date AS last_seen,
       CASE WHEN NOT is_actively_trading THEN ingested_at::date END AS inactive_since
  FROM reference.actively_trading_status
 ORDER BY symbol
"""


class TradingStatus(_Row):
    """Whether FMP lists one symbol as actively trading, and the dates of the reads that had it."""

    symbol: str
    name: str | None
    is_actively_trading: bool
    first_seen: dt.date
    last_seen: dt.date
    inactive_since: dt.date | None


async def actively_trading(symbol: str | None = None) -> list[TradingStatus]:
    """Each symbol of reference.actively_trading_status, active or not, by symbol. Source: FMP.

    symbol, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"), gives a list with only that
    symbol. A symbol that the table does not have raises ValueError: the table has only the symbols that the FMP
    list had on 2026-06-17 or later.
    """
    if symbol is None:
        return [TradingStatus(**r) for r in await _read(_LIST_SQL)]
    key = _ticker(symbol)
    rows = await _read(_SYMBOL_SQL, key) if key else []
    if not rows:
        raise ValueError(f"{symbol!r} is not a symbol of reference.actively_trading_status")
    return [TradingStatus(**rows[0])]
