"""The pay of the named executives of each company, by year, from the summary compensation table of the company's proxy
statement (DEF 14A), as FMP (Financial Modeling Prep) gives it. Source: FMP, via reference.executive_compensation.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-28: 370,997 rows for 2,959 tickers, all from FMP. A ticker can have more than 25 years.
The table is large: usa_executive_compensation() reads only the rows of one ticker, through the index on
(ticker, year, name_and_position).

usa_executive_compensation() gives the rows as the table stores them, with these rules:
- One row is one executive in one year of one filing. name_and_position is the name and the position in one text.
- The key of the table is (ticker, year, name_and_position), thus a title change in a later filing can give 2 rows
  for one person and year. as_of is the date (US/Eastern) of the last write of each row: the newest run has the
  newest as_of.
- year is the fiscal year of the pay, not the year of the filing (the pay of a fiscal year is in a proxy statement
  of the next year).
- acceptance_time is the time that SEC accepted the filing, as FMP gives it with no time zone (SEC uses US/Eastern).
- Near-equal rows: 1,658 rows repeat a person, position and year of another row, with a text that differs only in
  punctuation, spaces or letter case, and mostly with other amounts. They stay, because no rule shows which row is
  right. Thus a sum of the pay of a company can count a person 2 times (1,626 cases on 2026-12-28).
- total can differ from the sum of the 6 parts by more than 5 (3,995 of the 201,369 rows of 2015 to 2026).
- A few amounts are clearly wrong at FMP: 4 rows have a total above 200 billion, 31 rows have a negative total, and 5
  rows have a year after the year of the filing. Look at the parts before you use a total.
- In filings before 2007, option_award can be a number of options or 0: the pay table of that time gave the number of
  options, not their value.
- No quote: the table stores no currency. The SEC rule for this table asks for dollars (17 CFR 229.402, Instruction 2 to
  Item 402(c)), but it does not prove the currency of each FMP row.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

# fetch() sets the time zone to US/Eastern, thus ingested_at::date is the Eastern date. Both reads lead with ticker, the
# first column of the unique index (ticker, year, name_and_position).
_TICKER_SQL = """
SELECT ticker, cik, company_name, year, name_and_position, salary, bonus, stock_award, option_award,
       incentive_plan_compensation, all_other_compensation, total, filing_date, acceptance_time, filing_url,
       ingested_at::date AS as_of
  FROM reference.executive_compensation
 WHERE ticker = $1
 ORDER BY year DESC, name_and_position
"""

_YEAR_SQL = """
SELECT ticker, cik, company_name, year, name_and_position, salary, bonus, stock_award, option_award,
       incentive_plan_compensation, all_other_compensation, total, filing_date, acceptance_time, filing_url,
       ingested_at::date AS as_of
  FROM reference.executive_compensation
 WHERE ticker = $1 AND year = $2
 ORDER BY name_and_position
"""


class ExecutiveCompensation(_Row):
    """The pay of one executive in one year, from one proxy statement."""

    ticker: str
    cik: str | None
    company_name: str | None
    year: int
    name_and_position: str
    salary: Decimal | None
    bonus: Decimal | None
    stock_award: Decimal | None
    option_award: Decimal | None
    incentive_plan_compensation: Decimal | None
    all_other_compensation: Decimal | None
    total: Decimal | None
    filing_date: dt.date | None
    acceptance_time: dt.datetime | None
    filing_url: str | None
    as_of: dt.date


async def usa_executive_compensation(ticker: str, year: int | None = None) -> list[ExecutiveCompensation]:
    """The pay of the named executives of one company, the newest year first. Source: FMP.

    ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). year keeps only that fiscal
    year. A person can come 2 times in one year (see the module text). A ticker or a year with no rows
    gives an empty list. A blank ticker raises ValueError.
    """
    key = _ticker(ticker) or ""
    if not key:
        raise ValueError("give a ticker, for example 'AAPL'")
    rows = await _read(_TICKER_SQL, key) if year is None else await _read(_YEAR_SQL, key, year)
    return [ExecutiveCompensation(**r) for r in rows]
