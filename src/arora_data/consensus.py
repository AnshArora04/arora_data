"""The consensus of the analysts for a company: the estimates of each fiscal year (revenue, EBITDA, EPS), and the
estimated against the actual EPS and revenue of each earnings report. Source: FMP (Financial Modeling Prep, a vendor),
via estimates.consensus_estimates and estimates.earnings_surprises.

FMP data is not public: do not publish the rows.

The tables (all rows have source 'fmp'):
- consensus_estimates on 2026-12-30: 40,294 rows of 3,414 tickers, 31,637 (ticker, fiscal_year) pairs, fiscal years
  1999 to 2034. All rows are annual (fiscal_quarter 0), and consensus_estimates() reads only these. estimate_date is
  the end of the fiscal year, not the day of the estimate.
- earnings_surprises on 2026-12-19: 82,542 rows of 3,638 tickers, dates from 1972-03-12 to 2027-09-14, plus 5
  placeholder rows on 1970-01-01 (2026-12-20).

Caution: the unique key of consensus_estimates includes estimate_date, and FMP moves that date by a day or two from
one read to the next (for example the last Saturday or the last day of a month in two reads). Thus the table keeps the
rows of old reads. consensus_estimates() gives one row for each fiscal year: the
row of the newest read (ingested_at). The row of a fiscal year can be months old, because FMP stops to give it.

The functions give the rows oldest first, with these rules:
- The estimates are means of the analysts. analyst_count counts the analysts of the revenue only: FMP has another count
  for the EPS, which the table does not store. With a count of 0 (1.2 % of the fiscal years), revenue_estimate is None,
  and an ebitda_estimate of 0 is None too. The EPS stays: it is often the only estimate of a company with no revenue. An
  EPS of 0 can then mean that FMP has none.
- A future fiscal year (estimate_date after today) whose last read is more than 30 days old: the values stay, and the
  call gives a warning with the years (4 % of the future years). FMP does not give the year any more, or the main repo
  does not read the ticker any more. We do not know which.
- The past revenue estimates are compared with the revenue of the annual income statement that ends within 45 days of
  estimate_date. When their median ratio is above 2 or below 1/2, the values stay, and the call gives a warning with the
  number of years. This is so for 4 % of the tickers with such years. The cause can be another currency, another unit or
  another kind of revenue (for example at banks). The EBITDA and the EPS are not tested.
- The amounts are in the currency of FMP for the ticker, which is not known: the tables have no currency column. eps is
  for each share.
- fiscal_year is FMP's label. It can be different from the label of our statements for the same date (2.0 % of the
  fiscal years with a statement): compare by date, not by label.
- A company that changed the end of its fiscal year can have two fiscal years on dates less than 200 days apart, often
  with the same revenue estimate.
- No quote: the tables store no currency.
- earnings_surprises: date is the day of the report. A future report has eps_actual and revenue_actual None (4,375 rows
  after 2026-12-19). A report can have two rows: an old row on the planned date with no actual values, and a row on
  the real date (some days later). The functions give both rows.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from statistics import median

from arora_data._readers import _read, _ticker, _warn
from arora_data.catalog import _Row
from arora_data.dates import today_et

# The unique index (ticker, fiscal_year, fiscal_quarter, estimate_date) gives the rows of the ticker; the newest read
# of each fiscal year wins. revenue is of the annual statement that ends nearest to estimate_date.
_ESTIMATES_SQL = """
SELECT DISTINCT ON (e.fiscal_year)
       e.ticker, e.fiscal_year, e.fiscal_quarter, e.estimate_date, e.revenue_estimate, e.ebitda_estimate,
       e.eps_estimate, e.analyst_count, e.ingested_at, i.revenue
  FROM estimates.consensus_estimates e
  LEFT JOIN fundamentals.income_statements i
    ON i.ticker = e.ticker AND i.period = 'annual' AND i.revenue > 0
   AND i.period_end_date BETWEEN e.estimate_date - 45 AND e.estimate_date + 45
 WHERE e.ticker = $1 AND e.fiscal_quarter = 0
 ORDER BY e.fiscal_year, e.ingested_at DESC, e.estimate_date DESC,
          abs(i.period_end_date - e.estimate_date)
"""

# The unique index is (ticker, date).
_SURPRISES_SQL = """
SELECT ticker, date, eps_estimated, eps_actual, revenue_estimated, revenue_actual
  FROM estimates.earnings_surprises
 WHERE ticker = $1
 ORDER BY date
"""


_OLD = dt.timedelta(30)  # the main repo reads each ticker that it follows each night
_FAR = 2  # times the revenue


class ConsensusEstimate(_Row):
    """The consensus estimates of one ticker for one fiscal year, from the newest read. estimate_date is the end of
    the fiscal year; ingested_at is the time of the read. analyst_count counts the analysts of the revenue
    only."""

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

    ticker is in the FMP form, any case, with or without spaces at the ends: "AAPL", "brk-b". A ticker with no stored
    row raises ValueError. With 0 analysts of the revenue, revenue_estimate is None. The call gives a warning when
    the last read of a future year is more than 30 days old, and when the past revenue estimates are typically more
    than 2 times away from the revenue.
    """
    rows = await _rows(_ESTIMATES_SQL, ticker, "consensus estimates")
    symbol, today = rows[0]["ticker"], today_et()
    ratios = []
    for r in rows:
        revenue = r.pop("revenue")
        if r["analyst_count"] == 0:
            r.update(revenue_estimate=None, ebitda_estimate=r["ebitda_estimate"] or None)
        if revenue and r["revenue_estimate"]:
            ratios.append(r["revenue_estimate"] / revenue)
    if old := [str(r["fiscal_year"]) for r in rows
               if r["estimate_date"] > today and today - today_et(r["ingested_at"]) > _OLD]:
        _warn(f"{symbol}: the last read of the fiscal years {', '.join(old)} is more than {_OLD.days} days old"
              " (ingested_at)", stacklevel=2)
    if ratios and not 1 <= _FAR * median(ratios) <= _FAR ** 2:
        times = Decimal(f"{median(ratios):.2g}")  # 2 digits, and below in full: 1200, not 1.2E+3
        _warn(f"{symbol}: the past revenue estimates are typically {times:f} times the revenue (years compared:"
              f" {len(ratios)}). They can be in another currency or unit, or of another kind of revenue", stacklevel=2)
    return [ConsensusEstimate(**r) for r in rows]


async def earnings_surprises(ticker: str) -> list[EarningsSurprise]:
    """The estimated and the actual EPS and revenue of each earnings report of ticker, oldest first. Source: FMP, via
    estimates.earnings_surprises.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". A ticker with no stored row raises ValueError.
    """
    return [EarningsSurprise(**r) for r in await _rows(_SURPRISES_SQL, ticker, "earnings surprises")]
