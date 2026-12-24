"""The financial statements of a company as it filed them (the XBRL values of the 10-K and 10-Q, not standardized):
the income statement, the balance sheet, the cash flow statement or the full report, annual or quarterly. Source:
FMP (Financial Modeling Prep, a vendor), via the 8 fundamentals.*_as_reported tables.

FMP data is not public: do not publish the rows.

The tables on 2026-12-19 (all rows have source 'fmp'), annual and quarterly, for about 3,300 tickers:
- income_statements_as_reported: 32,599 and 97,723 rows.
- balance_sheets_as_reported: 32,608 and 102,593 rows.
- cash_flow_statements_as_reported: 32,643 and 94,054 rows.
- financial_statements_full_as_reported: 32,707 and 102,773 rows.
The fiscal years are 2009 to 2027 (annual) and 2009 to 2028 (quarterly).

The function gives the rows as the tables store them, oldest fiscal year (and quarter) first, with these rules:
- data is the statement: one key for each XBRL item, in the lower case form of FMP (for example "netincomeloss",
  "earningspersharediluted"). A number with a fraction is a Decimal, a whole number an int. A row can also have
  text items and null values, most of them in the full report (for example "auditorname", "documenttype"). The keys
  change from company to company and from year to year.
- fiscal_quarter is "Q1" to "Q4" for a quarterly row, and None for an annual row. A company files no 10-Q for Q4,
  thus FMP gives fewer Q4 rows (income: 17,335 Q4 rows against about 27,000 for Q2 and Q3 on 2026-12-20).
- The fiscal year is the fiscal year of FMP, thus it can be after the calendar year of period_end_date (for example
  fiscal year 2027 for a period end in the first days of January 2026).
- No quote: the keys of data mix amounts, share counts, EPS, ratios and text, so no currency conversion is given.
"""
from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from typing import Literal

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

Statement = Literal["income", "balance", "cash_flow", "full"]
Period = Literal["annual", "quarterly"]
_NAMES = {"income": "income_statements", "balance": "balance_sheets", "cash_flow": "cash_flow_statements",
          "full": "financial_statements_full"}
STATEMENTS: tuple[str, ...] = tuple(_NAMES)
PERIODS: tuple[str, ...] = ("annual", "quarterly")


def _sql(statement: str, period: str) -> str:
    # The primary key of each table starts with (ticker, fiscal_year). The table names are constants from _NAMES.
    table = f"fundamentals.{_NAMES[statement]}_as_reported{'_quarterly' if period == 'quarterly' else ''}"
    quarter = "fiscal_quarter" if period == "quarterly" else "NULL::text AS fiscal_quarter"
    return (f"SELECT ticker, fiscal_year, {quarter}, period_end_date, reported_currency, data FROM {table}"  # noqa: S608 - constants only
            f" WHERE ticker = $1 ORDER BY fiscal_year{', fiscal_quarter' if period == 'quarterly' else ''}")


_SQL = {(s, p): _sql(s, p) for s in STATEMENTS for p in PERIODS}


class ReportedStatement(_Row):
    """One statement of one ticker as filed. data holds its XBRL items; the amounts are in reported_currency."""

    ticker: str
    fiscal_year: int
    fiscal_quarter: str | None
    period_end_date: dt.date | None
    reported_currency: str | None
    data: dict  # bare dict: frames.to_df gives it a pl.Object column


async def usa_statements_as_reported(
    ticker: str, statement: Statement = "income", period: Period = "annual"
) -> list[ReportedStatement]:
    """The statements of ticker as filed, oldest fiscal year (and quarter) first. Source: FMP, via
    fundamentals.<statement>_as_reported(_quarterly).

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". statement is "income" (default), "balance",
    "cash_flow" or "full" (the full report: the items of the three statements and of the cover page). period is
    "annual" (default) or "quarterly". Another statement or period, or a ticker with no stored row, raises ValueError.
    """
    if statement not in STATEMENTS:
        raise ValueError(f"statement must be one of {', '.join(STATEMENTS)}, not {statement!r}")
    if period not in PERIODS:
        raise ValueError(f"period must be one of {', '.join(PERIODS)}, not {period!r}")
    symbol = _ticker(ticker) or ""
    rows = await _read(_SQL[statement, period], symbol) if symbol else []
    if not rows:
        raise ValueError(f"{ticker!r} has no stored {period} {statement} statement as reported")
    # asyncpg gives jsonb as text. A fraction becomes a Decimal, never a float.
    return [ReportedStatement(**{**r, "data": json.loads(r["data"], parse_float=Decimal)}) for r in rows]
