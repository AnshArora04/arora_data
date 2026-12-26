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
- The history is not complete in the early years: a member that FMP does not have is missing with no warning. The number
  of members that the rule gives on 1 July of a year (2026-12-26):

  | Index (real size)  | 1994 | 1998 | 2002 | 2006 | 2010 | 2014 | 2016 | 2018 | 2020 | 2022 | 2024 | 2026 |
  |--------------------|------|------|------|------|------|------|------|------|------|------|------|------|
  | sp500 (about 500)  | 397  | 410  | 447  | 465  | 475  | 483  | 490  | 497  | 502  | 501  | 502  | 503  |
  | nasdaq (about 100) | 9    | 55   | 78   | 88   | 92   | 97   | 101  | 100  | 100  | 101  | 101  | 102  |
  | dowjones (30)      | 30   | 30   | 30   | 30   | 30   | 29   | 29   | 29   | 30   | 30   | 30   | 30   |

  Before 1994-01-01 dowjones gives no member, before 1985-01-31 nasdaq gives none, and before 1957-03-04 sp500 gives none.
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


async def index_constituents(index_name: str, date: dt.date) -> list[IndexConstituent]:
    """The members of one index as of date: the tickers that are in the index on that day, by ticker. Source: FMP.

    index_name is a name that the table holds: "sp500", "nasdaq" (the Nasdaq-100) or "dowjones" on 2026-12-19 (any
    case and spacing). Another name raises ValueError with the stored names.
    date is necessary: a call with no date fails, and a value that is not a date raises ValueError. A date in the future
    gives the members that the table has for that day now.
    The history is not complete before about 2018 (sp500) and 2016 (nasdaq), and dowjones has 29 of 30 members in some
    years from 2014 to 2018: see the numbers for each year in the module text.
    """
    if not isinstance(date, dt.date):
        raise ValueError(f"date {date!r}: give a date, for example datetime.date(2020, 1, 2)")
    names = [r["index_name"] for r in await _read(_NAMES_SQL)]
    key = index_name.strip().lower() if isinstance(index_name, str) else None
    if key not in names:
        raise ValueError(f"{index_name!r} is not a stored index: use one of {', '.join(names)}")
    return [IndexConstituent(**r) for r in await _read(_MEMBERS_SQL, key, date)]
