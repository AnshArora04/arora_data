"""The symbols that traded on a date, from the list of trading symbols of FMP (Financial Modeling Prep), on all
exchanges. Source: FMP, via reference.actively_trading_status.

FMP data is for internal use only: do not publish the rows.

The main repo reads the FMP list each Saturday (one read was on a Friday, 2026-07-31). The answer for a date comes from
the newest read on or before that date, and read_date gives the date of this read (US/Eastern). On 2026-12-26 the list
has 72,363 symbols, and 3,396 symbols of older reads had stopped.

- The first date is 2026-07-18. The earlier reads, from 2026-06-17, had only about 26,000 symbols, nearly all of the US.
  The read of 2026-07-18 was the first one with the other exchanges, and brought 42,205 new symbols.
- first_seen is the date of the first read that had the symbol. It is not the date of the listing.
- inactive_since is the date of the first read that did not have the symbol any more, else None. The symbol stopped in
  the days before this read. In an answer it is always after as_of, thus a test of an old date must not use it.
- name is the name in the last read that had the symbol.
- The 4 reads from 2026-09-19 to 2026-10-10 had only about 35,500 symbols. The function gives the other symbols too,
  because they came back on 2026-10-17. An inactive_since of 2026-09-19 can be up to 4 weeks too early.
- Known limit: a symbol that stopped and came back later shows no gap. The table then has only its first date, and the
  function gives it for the days of the gap too.

delisted_companies() gives the delisted companies, also those from before 2026-07-18. It is not complete before 2021.
"""
from __future__ import annotations

import datetime as dt
import warnings

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row
from arora_data.dates import today_et

FIRST_DATE = dt.date(2026, 7, 18)  # the first read with all the exchanges

# fetch() sets the time zone to US/Eastern, thus a timestamp::date is the Eastern date. Each read changes some rows, thus
# the dates of the rows give the dates of the reads.
_SQL = """
SELECT symbol, name, first_seen_at::date AS first_seen,
       CASE WHEN NOT is_actively_trading THEN ingested_at::date END AS inactive_since,
       (SELECT max(read.day)
          FROM reference.actively_trading_status r
         CROSS JOIN LATERAL (VALUES (r.first_seen_at::date), (r.last_seen_at::date), (r.ingested_at::date)) read (day)
         WHERE read.day <= $1) AS read_date
  FROM reference.actively_trading_status
 WHERE $2::text IS NULL OR symbol = $2
 ORDER BY symbol
"""


class TradingSymbol(_Row):
    """One symbol that traded on a date, and the date of the read that says it."""

    symbol: str
    name: str | None
    first_seen: dt.date
    inactive_since: dt.date | None
    read_date: dt.date


async def actively_trading(as_of: dt.date, symbol: str | None = None) -> list[TradingSymbol]:
    """The symbols that traded on as_of, by symbol, on all exchanges. Source: FMP, one read each Saturday: read_date is
    the date of the read that the answer comes from.

    as_of is necessary. A date before 2026-07-18 (the first read with all the exchanges) or in the future raises
    ValueError.
    symbol, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"), gives a list with only that symbol.
    When it did not trade on as_of, the list is empty and one UserWarning gives its dates. A symbol that no read had
    raises ValueError.
    A symbol that stopped and came back later shows no gap.
    """
    if type(as_of) is not dt.date:  # a datetime is a date too, but has no order with one
        raise ValueError(f"as_of {as_of!r}: give a date, for example datetime.date(2026, 8, 15)")
    if as_of < FIRST_DATE:
        raise ValueError(f"as_of {as_of}: the first date is {FIRST_DATE}, because the earlier reads had nearly only US symbols")
    if as_of > today_et():
        raise ValueError(f"as_of {as_of} is in the future")
    key = None if symbol is None else _ticker(symbol) or ""
    rows = [TradingSymbol(**r) for r in await _read(_SQL, as_of, key)]
    if symbol is not None and not rows:
        raise ValueError(f"{symbol!r} is not a symbol of reference.actively_trading_status")
    traded = [r for r in rows if r.first_seen <= as_of and (r.inactive_since is None or r.inactive_since > as_of)]
    if symbol is not None and not traded:
        (row,) = rows
        why = (f"the first read that had it is of {row.first_seen}" if row.first_seen > as_of
               else f"the read of {row.inactive_since} did not have it any more")
        # No registry, so it is not deduplicated: warnings.warn shows a warning once per calling line.
        warnings.warn_explicit(f"{row.symbol} did not trade on {as_of}: {why}", UserWarning, __file__, 0)
    return traded
