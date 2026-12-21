"""The number of employees of a company at the end of each fiscal year, from its annual report. Source: FMP (Financial
Modeling Prep), via reference.employee_count_history.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-19: 57,236 rows for 3,381 tickers of the platform's universe, one row for each ticker and fiscal
year, from 1993-10-31 to 2026-10-31. A ticker has up to 34 years. FMP takes
the count from the annual report at SEC: form 10-K (52,908 rows), 10-K405 (2,421), 20-F (1,603), 40-F (303) or
10-K/A (1).

employee_counts() gives the rows as the table stores them:
- period_of_report is the last day of the fiscal year, filing_date is the date of the filing at SEC, and filing_url
  is the link to the filing index at SEC.
- employee_count is the number that the report gives, as FMP read it. Each report counts in its own way (for example
  full-time only, or full-time and part-time). 0 means that FMP found no count in the report (2,574 rows on
  2026-12-20). About 400 steps from one year to the next change by 10 times or more: most are FMP parse errors (a page
  number or another table read as the count), some are real (a spin-off).
- The table also has acceptance_time, the SEC acceptance time with no time zone. The function leaves it out:
  filing_date gives the day.
"""
from __future__ import annotations

import datetime as dt

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

# The unique index on (ticker, period_of_report) serves the read.
_COUNTS_SQL = """
SELECT ticker, cik, company_name, period_of_report, filing_date, form_type, employee_count, filing_url
  FROM reference.employee_count_history
 WHERE ticker = $1
 ORDER BY period_of_report
"""


class EmployeeCount(_Row):
    """The number of employees of one ticker at the end of one fiscal year, and the filing that gives it."""

    ticker: str
    cik: str | None
    company_name: str | None
    period_of_report: dt.date
    filing_date: dt.date | None
    form_type: str | None
    employee_count: int | None
    filing_url: str | None


async def employee_counts(ticker: str) -> list[EmployeeCount]:
    """The number of employees of one ticker at the end of each fiscal year, oldest first. Source: FMP.

    ticker is a ticker of the platform's universe, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is
    "BRK-B"). A ticker that the table does not have raises ValueError.
    """
    key = _ticker(ticker)
    rows = await _read(_COUNTS_SQL, key) if key else []
    if not rows:
        raise ValueError(f"{ticker!r} is not a ticker of reference.employee_count_history")
    return [EmployeeCount(**r) for r in rows]
