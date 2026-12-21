"""The financial rating of a company by FMP (Financial Modeling Prep, a vendor): a letter rating and 7 component
scores. Source: FMP, via estimates.financial_ratings.

FMP data is not public: do not publish the rows.

The table on 2026-12-19 (all rows have source 'fmp'): 835,521 rows of 3,633 tickers on 1,367 dates from 2018-04-12 to
2026-12-18. A ticker has 360 rows at most. Only 1,467 rows are before 2025; most tickers have one row for each trading
day from about the end of 2025.

The function gives the rows as the table stores them, oldest date first, with these rules:
- rating is the letter of FMP: "S+", "S", "S-", "A+", "A", "A-", "B+", "B", "B-", "C+", "C", "C-" or "D+", from the
  best to the worst. The scores are whole numbers from 1 (worst) to 5 (best): overall_score and the scores of the
  DCF, the ROE, the ROA, the debt to equity, the P/E and the P/B.
- date is the day of the rating in FMP.
"""
from __future__ import annotations

import datetime as dt

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

# The primary key is (ticker, date).
_SQL = """
SELECT ticker, date, rating, overall_score, dcf_score, roe_score, roa_score, debt_to_equity_score, pe_score, pb_score
  FROM estimates.financial_ratings
 WHERE ticker = $1
 ORDER BY date
"""


class FinancialRating(_Row):
    """The FMP rating of one ticker on date, with its component scores (1 worst to 5 best)."""

    ticker: str
    date: dt.date
    rating: str | None
    overall_score: int | None
    dcf_score: int | None
    roe_score: int | None
    roa_score: int | None
    debt_to_equity_score: int | None
    pe_score: int | None
    pb_score: int | None


async def financial_ratings(ticker: str) -> list[FinancialRating]:
    """The FMP ratings of ticker, oldest first. Source: FMP, via estimates.financial_ratings.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". A ticker with no stored row raises ValueError.
    """
    symbol = _ticker(ticker) or ""
    rows = await _read(_SQL, symbol) if symbol else []
    if not rows:
        raise ValueError(f"{ticker!r} has no stored financial ratings")
    return [FinancialRating(**r) for r in rows]
