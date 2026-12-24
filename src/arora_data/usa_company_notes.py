"""The securities that each company registers under Section 12(b) of its 10-K (notes, shares, units, warrants; for
example "2.500% Notes due 2030", a made-up title), as FMP (Financial Modeling Prep) lists them. Source: FMP, via
reference.company_notes. Only about 1 row of 3 is a debt security (Coverage, 2026-12-20: 926 of 2,862 rows), and
174 rows are table text, not a security.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-19: 2,862 rows for 895 tickers, all from FMP. Most companies of the platform's universe have
no notes in the table. title is the name of the note, as the company registers it at SEC.

usa_company_notes() gives the rows as the table stores them, with these rules:
- The notes of one ticker can have different as_of dates, thus a row stays after its last read: probably the main
  repo does not remove a note that FMP no longer gives, for example a note after its maturity. as_of is the date
  (US/Eastern) of the last read of each row: a matured note can have an older as_of than the other notes of its
  company.
- note_symbol is the symbol of the note, and exchange the exchange that lists it, as FMP gives them. exchange is
  None for 486 rows. 351 titles of one ticker are in the table more than 1 time, each with another note_symbol.
"""
from __future__ import annotations

import datetime as dt

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

# fetch() sets the time zone to US/Eastern, thus ingested_at::date is the Eastern date. The unique index on
# (ticker, title, note_symbol) serves the read.
_NOTES_SQL = """
SELECT ticker, cik, title, note_symbol, exchange, ingested_at::date AS as_of
  FROM reference.company_notes
 WHERE ticker = $1
 ORDER BY title, note_symbol
"""


class CompanyNote(_Row):
    """One note of one company, as FMP gave it on as_of."""

    ticker: str
    cik: str | None
    title: str
    note_symbol: str | None
    exchange: str | None
    as_of: dt.date


async def usa_company_notes(ticker: str) -> list[CompanyNote]:
    """The notes of one company, by title. Source: FMP.

    ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). A ticker with no notes gives an
    empty list. A blank ticker raises ValueError.
    """
    key = _ticker(ticker) or ""
    if not key:
        raise ValueError("give a ticker, for example 'AAPL'")
    return [CompanyNote(**r) for r in await _read(_NOTES_SQL, key)]
