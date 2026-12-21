"""The members of the S&P 500, the Nasdaq-100 and the Dow Jones Industrial Average on a date, with the date each member
came in and went out of the index. Source: FMP (Financial Modeling Prep), via reference.index_constituents.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-19: 2,358 rows, all from FMP. One row is one membership period of one ticker in one index:
- sp500: 1,774 rows, 503 current members, effective dates from 1957-03-04.
- nasdaq (the Nasdaq-100): 523 rows, 101 current members, effective dates from 1985-01-31.
- dowjones: 61 rows, 30 current members, effective dates from 1994-01-01.

index_constituents() gives the rows as the table stores them, with these rules:
- A ticker is a member on a date when effective_date <= date and removal_date is None or after the date. A current
  member has no removal_date. A ticker can have more than 1 period in one index (139 sp500 tickers on 2026-12-19).
- The history is not complete in the early years: the rule gives 418 sp500 members on 2000-01-03 and 475 on
  2010-01-04, against about 500 in the real index. From 2020 the counts are 502 or 503 (sp500), 100 or 101
  (nasdaq) and 30 (dowjones).
- 392 rows have removal_date equal to effective_date: they are never a member on a date.
- effective_date of a period that FMP made from a removal can be wrong: a ticker can have a short period (some days)
  that starts on the day of its removal.
- sector, sub_sector, headquarters, cik and founded have values only for the current members (634 rows). reason is
  the reason of the removal: each removed period has one, and a current member has None.
- A ticker can belong to 2 companies at different times (for example a one-letter ticker). On an old date a ticker
  can be listed 2 times; security_name shows the company.
"""
from __future__ import annotations

import datetime as dt

from arora_data._readers import _read
from arora_data.catalog import _Row
from arora_data.dates import today_et

# The table is small (2,358 rows on 2026-12-19).
_NAMES_SQL = "SELECT DISTINCT index_name FROM reference.index_constituents ORDER BY index_name"

# The index on (index_name, effective_date DESC) serves the read.
_MEMBERS_SQL = """
SELECT index_name, ticker, security_name, effective_date, removal_date, sector, sub_sector, headquarters, cik, founded,
       reason
  FROM reference.index_constituents
 WHERE index_name = $1 AND effective_date <= $2 AND (removal_date IS NULL OR removal_date > $2)
 ORDER BY ticker, effective_date
"""


class IndexConstituent(_Row):
    """One membership period of one ticker in one index."""

    index_name: str
    ticker: str
    security_name: str | None
    effective_date: dt.date
    removal_date: dt.date | None
    sector: str | None
    sub_sector: str | None
    headquarters: str | None
    cik: str | None
    founded: str | None
    reason: str | None


async def index_constituents(index_name: str, date: dt.date | None = None) -> list[IndexConstituent]:
    """The members of one index on date (default: today in US/Eastern), by ticker. Source: FMP.

    index_name is a name that the table holds: "sp500", "nasdaq" (the Nasdaq-100) or "dowjones" on 2026-12-19 (any
    case and spacing). Another name raises ValueError with the stored names. The history is not complete before about
    2020: see the module text.
    """
    on = date or today_et()
    names = [r["index_name"] for r in await _read(_NAMES_SQL)]
    key = index_name.strip().lower() if isinstance(index_name, str) else None
    if key not in names:
        raise ValueError(f"{index_name!r} is not a stored index: use one of {', '.join(names)}")
    return [IndexConstituent(**r) for r in await _read(_MEMBERS_SQL, key, on)]
