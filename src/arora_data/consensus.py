"""The consensus of the analysts for a company: the estimates of each fiscal year (revenue, EBITDA, EPS), and the
estimated against the actual EPS and revenue of each earnings report. Source: FMP (Financial Modeling Prep, a vendor),
via estimates.consensus_estimates and estimates.earnings_surprises.

FMP data is not public: do not publish the rows.

The tables on 2026-12-19 (all rows have source 'fmp'):
- consensus_estimates: 39,980 rows of 3,375 tickers, 31,358 (ticker, fiscal_year) pairs, fiscal years 1999 to 2034.
  All rows are annual (fiscal_quarter 0). estimate_date is the end of the fiscal year, not the day of the estimate.
- earnings_surprises: 82,542 rows of 3,638 tickers, dates from 1972-03-12 to 2027-09-14, plus 5 placeholder rows on
  1970-01-01 (2026-12-20).

Caution: the unique key of consensus_estimates includes estimate_date, and FMP moves that date by a day or two from
one read to the next (for example the last Saturday or the last day of a month in two reads). Thus the table keeps the
rows of old reads (8,463 pairs have two or three rows). consensus_estimates() gives one row for each fiscal year: the
row of the newest read (ingested_at). The row of a fiscal year can be months old, because FMP stops to give it (also
for some future fiscal years): test ingested_at.

The functions give the rows oldest first, with these rules:
- The estimates are means of analyst_count analysts. The amounts are in the currency of FMP for the ticker (the tables
  have no currency column); eps is for each share.
- fiscal_year is FMP's label. For a fiscal year that ends in the first days of January (a 52-53 week year), the label
  can be one year too high, thus a ticker can lack one fiscal year and have another one 2 times (53 tickers on
  2026-12-20; Coverage E1, a Backend fix is open).
- No quote: the tables store no currency.
- earnings_surprises: date is the day of the report. A future report has eps_actual and revenue_actual None (4,375 rows
  after 2026-12-19). A report can have two rows: an old row on the planned date with no actual values, and a row on
  the real date (some days later). The functions give both rows.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

# The unique index (ticker, fiscal_year, fiscal_quarter, estimate_date) gives the rows of the ticker; the newest read
# of each fiscal year wins.
_ESTIMATES_SQL = """
SELECT DISTINCT ON (fiscal_year, fiscal_quarter)
       ticker, fiscal_year, fiscal_quarter, estimate_date, revenue_estimate, ebitda_estimate, eps_estimate,
       analyst_count, ingested_at
  FROM estimates.consensus_estimates
 WHERE ticker = $1
 ORDER BY fiscal_year, fiscal_quarter, ingested_at DESC, estimate_date DESC
"""

# The unique index is (ticker, date).
_SURPRISES_SQL = """
SELECT ticker, date, eps_estimated, eps_actual, revenue_estimated, revenue_actual
  FROM estimates.earnings_surprises
 WHERE ticker = $1
 ORDER BY date
"""


class ConsensusEstimate(_Row):
    """The consensus estimates of one ticker for one fiscal year, from the newest read. estimate_date is the end of
    the fiscal year; ingested_at is the time of the read."""

    ticker: str
    fiscal_year: int
    fiscal_quarter: int | None
    estimate_date: dt.date
    revenue_estimate: Decimal | None
    ebitda_estimate: Decimal | None
    eps_estimate: Decimal | None
    analyst_count: int | None
    ingested_at: dt.datetime


class EarningsSurprise(_Row):
    """The estimated and the actual EPS and revenue of one earnings report. The actual values are None before the
    report."""

    ticker: str
    date: dt.date
    eps_estimated: Decimal | None
    eps_actual: Decimal | None
    revenue_estimated: Decimal | None
    revenue_actual: Decimal | None


async def _rows(sql: str, ticker: str, kind: str) -> list[dict]:
    symbol = _ticker(ticker) or ""
    rows = await _read(sql, symbol) if symbol else []
    if not rows:
        raise ValueError(f"{ticker!r} has no stored {kind}")
    return rows


async def consensus_estimates(ticker: str) -> list[ConsensusEstimate]:
    """The consensus estimates of ticker, one row for each fiscal year (the newest read), oldest fiscal year first.
    Source: FMP, via estimates.consensus_estimates.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". A ticker with no stored row raises ValueError.
    """
    return [ConsensusEstimate(**r) for r in await _rows(_ESTIMATES_SQL, ticker, "consensus estimates")]


async def earnings_surprises(ticker: str) -> list[EarningsSurprise]:
    """The estimated and the actual EPS and revenue of each earnings report of ticker, oldest first. Source: FMP, via
    estimates.earnings_surprises.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". A ticker with no stored row raises ValueError.
    """
    return [EarningsSurprise(**r) for r in await _rows(_SURPRISES_SQL, ticker, "earnings surprises")]
