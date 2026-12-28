"""The securities that each company registers under Section 12(b) of its 10-K (notes, shares, units, warrants; for
example "2.500% Notes due 2030", a made-up title), as FMP (Financial Modeling Prep) lists them. Source: FMP, via
reference.company_notes.

FMP data is for internal use only: do not publish the rows.

usa_company_notes() gives the rows of the last read that gave rows for this ticker. On 2026-12-28 these are
2,486 rows of 906 tickers; most companies of the platform's universe have no row. The table also keeps 389 older rows
that FMP no longer gives (many are the same security with another spelling of the title): the function leaves them out.
- Only about 1 row of 3 is a debt security (805 rows, by the words of the title). 100 to 140 rows are text of the filing
  table (for example "Title of class"), not a security.
- as_of is the date (US/Eastern) of the newest read. The main repo reads the list each week. For 29 active tickers
  as_of is weeks older than the last weekly read: FMP gives nothing for them now.
- FMP still gives some notes after their maturity: a new as_of does not prove that a note still exists.
- title is the name of the security, as the company registers it at SEC. note_symbol and exchange are as FMP gives
  them: for a note, note_symbol is often the ticker of the company. exchange is None for 398 rows. A title can come more
  than 1 time, each with another note_symbol (265 titles).
"""
from __future__ import annotations

import datetime as dt

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

# fetch() sets the time zone to US/Eastern, thus ingested_at::date is the Eastern date. The unique index on
# (ticker, title, note_symbol) serves both reads. Only the newest read: a row stays in the table when FMP drops it or
# changes the spelling of its title.
_NOTES_SQL = """
SELECT ticker, cik, title, note_symbol, exchange, ingested_at::date AS as_of
  FROM reference.company_notes
 WHERE ticker = $1
   AND ingested_at::date = (SELECT max(ingested_at)::date FROM reference.company_notes WHERE ticker = $1)
 ORDER BY title, note_symbol
"""


class CompanyNote(_Row):
    """One registered security of one company, as FMP gave it on as_of."""

    ticker: str
    cik: str | None
    title: str
    note_symbol: str | None
    exchange: str | None
    as_of: dt.date


async def usa_company_notes(ticker: str) -> list[CompanyNote]:
    """The securities that one company registers under Section 12(b), by title. Source: FMP.

    ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). It gives only the rows
    of the newest read (as_of). A ticker with no row gives an empty list. A blank ticker raises ValueError.
    """
    key = _ticker(ticker) or ""
    if not key:
        raise ValueError("give a ticker, for example 'AAPL'")
    return [CompanyNote(**r) for r in await _read(_NOTES_SQL, key)]
