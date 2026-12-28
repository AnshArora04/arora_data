"""The grades of the analysts for a company: each grade of each firm, and the buy, hold and sell counts. Source: FMP
(Financial Modeling Prep, a vendor), via estimates.analyst_grades, estimates.grades_consensus and
estimates.grades_historical.

FMP data is not public: do not publish the rows.

The tables on 2026-12-19 (all rows have source 'fmp'):
- analyst_grades: 592,846 rows of 3,113 tickers, dates from 2011-12-07 to 2026-12-18. A ticker has 2,750 rows at most.
  action is "maintain" (79 %), "downgrade", "upgrade", or "" (1 row).
- grades_consensus (on 2026-12-28): 511,628 rows of 3,140 tickers on 180 dates from 2026-06-14 to 2026-12-28. The main
  repo reads the counts of each ticker each day, also at the weekend, thus a row is the state on date. 18 days have no
  row, because the read did not run (17 in July and 2026-11-02), and 2026-08-07 has only a part of the tickers. FMP
  gives no history, thus these days cannot be read again. consensus is "Strong Buy", "Buy", "Hold" or "Sell" (no row
  had None on 2026-12-28).
- grades_historical: 237,840 rows of 3,339 tickers, one row for each month (the first day) from 2018-03-01 to
  2026-12-01. Most tickers start in 2019-01 or later, and some months inside the range have no row (FMP's data).

The functions give the rows as the tables store them, by ticker and then the oldest date first, with these rules:
- One analyst_grades row is one grade of one firm (grading_company) on date: new_grade, the grade before
  (previous_grade) and the action. The grades are the words of each firm (for example "Buy", "Outperform",
  "Overweight").
- The counts of grades_consensus and grades_historical come from two FMP sources and do not agree (the buy count of
  one ticker on one date can be more than 3 times as large in one table as in the other).
"""
from __future__ import annotations

import datetime as dt
import warnings

from arora_data._readers import _check_range, _read, _ticker, _tickers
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
    return (f"SELECT {', '.join(model.model_fields)} FROM estimates.{table} WHERE ticker = ANY($1)"  # noqa: S608 - constants only
            f" AND date >= $2 AND date <= $3 ORDER BY {order}")


_GRADES_SQL = _sql("analyst_grades", AnalystGrade, "ticker, date, grading_company")
_CONSENSUS_SQL = _sql("grades_consensus", GradesConsensus, "ticker, date")
_HISTORICAL_SQL = _sql("grades_historical", GradeCounts, "ticker, date")

# Which of these tickers are stored at all? One index lookup each, only for those with no row in the dates (as stock()).
_KNOWN_SQL = """
SELECT k.ticker FROM unnest($1::text[]) AS k(ticker)
 CROSS JOIN LATERAL (SELECT 1 FROM estimates.{table} WHERE ticker = k.ticker LIMIT 1) AS stored
"""


async def _rows(sql: str, table: str, ticker: str | list[str], start: dt.date | None, end: dt.date | None) -> list[dict]:
    """The rows of one or more tickers dated from start to end. A ticker that the table does not hold gives a warning, or
    ValueError when the table holds none of them."""
    start, end = start or dt.date.min, end or dt.date.max
    _check_range(start, end)
    given = _tickers(ticker)
    keys = [_ticker(t) or "" for t in given]
    rows = await _read(sql, keys, start, end)
    stored = {r["ticker"] for r in rows}
    if no_row := sorted(set(keys) - stored):
        stored |= {r["ticker"] for r in await _read(_KNOWN_SQL.format(table=table), no_row)}
        unknown = [t for t, key in zip(given, keys, strict=True) if key not in stored]
        names = dict.fromkeys(map(repr, unknown))  # each one time, as the caller wrote it
        text = f"estimates.{table} has no ticker {', '.join(names)}"
        if len(unknown) == len(given):
            raise ValueError(text)
        if unknown:
            warnings.warn(f"{text}: no rows for {'it' if len(names) == 1 else 'them'}", stacklevel=3)
    return rows


async def analyst_grades(ticker: str | list[str], start: dt.date | None = None, end: dt.date | None = None
                         ) -> list[AnalystGrade]:
    """Each grade of each firm for one or more stocks, dated from start to end, oldest first (then by firm). Source: FMP,
    via estimates.analyst_grades.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". start and end are None for no limit: thus the
    default gives all the stored grades. For one day, give the same date two times. A stored ticker with no grade in the
    dates gives []. A ticker with no stored row raises ValueError.

    ticker can also be a list of tickers: one query reads them all. The result is one flat list, sorted by ticker and
    then by date. A ticker of the list with no stored row gives no rows, and the call gives one warning that names each
    such ticker; when the table holds none of them, it raises ValueError. Another collection (a tuple, a set, a table
    column) raises TypeError.

    A read stops after 5 seconds with an error: ask for the full history of hundreds of tickers in parts.
    """
    return [AnalystGrade(**r) for r in await _rows(_GRADES_SQL, "analyst_grades", ticker, start, end)]


async def grades_consensus(ticker: str | list[str], start: dt.date | None = None, end: dt.date | None = None
                           ) -> list[GradesConsensus]:
    """The grade counts and the consensus grade of one or more stocks, one row for each day of read since 2026-06-14,
    dated from start to end, oldest first. Source: FMP, via estimates.grades_consensus.

    ticker, start and end work as in analyst_grades(): one ticker or a list, None for no limit, and a warning or
    ValueError for a ticker with no stored row.
    """
    return [GradesConsensus(**r) for r in await _rows(_CONSENSUS_SQL, "grades_consensus", ticker, start, end)]


async def grades_historical(ticker: str | list[str], start: dt.date | None = None, end: dt.date | None = None
                            ) -> list[GradeCounts]:
    """The grade counts of one or more stocks, one row for each month (its first day) since 2018-03-01, dated from start
    to end, oldest first. Source: FMP, via estimates.grades_historical.

    ticker, start and end work as in analyst_grades(): one ticker or a list, None for no limit, and a warning or
    ValueError for a ticker with no stored row.
    """
    return [GradeCounts(**r) for r in await _rows(_HISTORICAL_SQL, "grades_historical", ticker, start, end)]
