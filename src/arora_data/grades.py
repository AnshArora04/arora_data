"""The grades of the analysts for a company: each grade change of each firm, and the buy, hold and sell counts. Source:
FMP (Financial Modeling Prep, a vendor), via estimates.analyst_grades, estimates.grades_consensus and
estimates.grades_historical.

FMP data is not public: do not publish the rows.

The tables on 2026-12-19 (all rows have source 'fmp'):
- analyst_grades: 592,846 rows of 3,113 tickers, dates from 2011-12-07 to 2026-12-18. A ticker has 2,750 rows at most.
  action is "maintain" (79 %), "downgrade", "upgrade", or "" (1 row).
- grades_consensus: 484,740 rows of 3,124 tickers on 171 dates from 2026-06-14 to 2026-12-19. The main repo reads the
  counts of each ticker each day, thus a row is the state on date. consensus is "Strong Buy", "Buy", "Hold" or "Sell"
  (no row had None on 2026-12-20).
- grades_historical: 237,840 rows of 3,339 tickers, one row for each month (the first day) from 2018-03-01 to
  2026-12-01. Most tickers start in 2019-01 or later, and some months inside the range have no row (FMP's data).

The functions give the rows as the tables store them, oldest date first, with these rules:
- One analyst_grades row is one grade of one firm (grading_company) on date: new_grade, the grade before
  (previous_grade) and the action. The grades are the words of each firm (for example "Buy", "Outperform",
  "Overweight").
- The counts of grades_consensus and grades_historical come from two FMP sources and do not agree (the buy count of
  one ticker on one date can be more than 3 times as large in one table as in the other).
"""
from __future__ import annotations

import datetime as dt

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row


class AnalystGrade(_Row):
    """One grade of one firm for one ticker on date."""

    ticker: str
    date: dt.date
    grading_company: str
    previous_grade: str | None
    new_grade: str | None
    action: str | None


class GradeCounts(_Row):
    """The number of analysts with each grade for one ticker on date."""

    ticker: str
    date: dt.date
    strong_buy: int | None
    buy: int | None
    hold: int | None
    sell: int | None
    strong_sell: int | None


class GradesConsensus(GradeCounts):
    """The grade counts of one ticker as read on date, with the consensus grade."""

    consensus: str | None


def _sql(table: str, model: type[_Row], order: str) -> str:
    # The table, the columns (the model's fields) and the order are constants. Each table has a unique index that
    # starts with (ticker, date).
    return f"SELECT {', '.join(model.model_fields)} FROM estimates.{table} WHERE ticker = $1 ORDER BY {order}"  # noqa: S608 - constants only


_GRADES_SQL = _sql("analyst_grades", AnalystGrade, "date, grading_company")
_CONSENSUS_SQL = _sql("grades_consensus", GradesConsensus, "date")
_HISTORICAL_SQL = _sql("grades_historical", GradeCounts, "date")


async def _rows(sql: str, ticker: str, kind: str) -> list[dict]:
    symbol = _ticker(ticker) or ""
    rows = await _read(sql, symbol) if symbol else []
    if not rows:
        raise ValueError(f"{ticker!r} has no stored {kind}")
    return rows


async def analyst_grades(ticker: str) -> list[AnalystGrade]:
    """Each grade of each firm for ticker, oldest first (then by firm). Source: FMP, via estimates.analyst_grades.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". A ticker with no stored row raises ValueError.
    """
    return [AnalystGrade(**r) for r in await _rows(_GRADES_SQL, ticker, "analyst grades")]


async def grades_consensus(ticker: str) -> list[GradesConsensus]:
    """The grade counts and the consensus grade of ticker, one row for each day of read since 2026-06-14, oldest
    first. Source: FMP, via estimates.grades_consensus.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". A ticker with no stored row raises ValueError.
    """
    return [GradesConsensus(**r) for r in await _rows(_CONSENSUS_SQL, ticker, "grades consensus")]


async def grades_historical(ticker: str) -> list[GradeCounts]:
    """The grade counts of ticker, one row for each month since 2018-03-01, oldest first. Source: FMP, via
    estimates.grades_historical.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". A ticker with no stored row raises ValueError.
    """
    return [GradeCounts(**r) for r in await _rows(_HISTORICAL_SQL, ticker, "historical grades")]
