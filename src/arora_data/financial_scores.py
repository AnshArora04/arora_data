"""The Altman Z-score and the Piotroski score of a company, with the statement values that FMP used, one row for each
date of an FMP read. Source: FMP (Financial Modeling Prep), via reference.financial_scores.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-19: 82,634 rows for 3,521 tickers of the platform's universe, from 2026-04-11. The main repo
reads the scores of each ticker once a week (at the weekend, about 3,250 tickers), and of about 20 tickers between.
Thus a ticker has about one row each week, on the date of the weekend read. The date is the date of the read, not
the date of a statement. The table keeps no history from before 2026-04-11.

financial_scores() gives the rows as the table stores them:
- altman_z_score is FMP's Altman Z-score (None for 270 rows); piotroski_score is 0 to 9.
- working_capital, total_assets, retained_earnings, ebit, total_liabilities and revenue are the statement values that
  FMP used, in the currency of the statements: for a foreign filer they are in its own currency (for example TWD), not
  in USD. market_cap is in that currency too, with the exception below.
- WARNING: for about 25 companies (read of 2026-12-26) FMP gives market_cap in another currency than the statements.
  FMP uses it in the score, thus their altman_z_score is wrong too, for example too high by 1 or more. No column shows
  these rows. Compare market_cap with another source before you use the score of a company that is
  or was foreign.
- reported_currency is the currency of the statements, as FMP gives it. The main repo stores it since 2026-12-22: it is
  None on each older row, and it can be None on a new row. Do not take None as USD.
- No quote argument, because of these rows: a conversion would give wrong amounts with no warning.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data._readers import _check_range, _read, _ticker
from arora_data.catalog import _Row
from arora_data.dates import today_et

# The unique index on (ticker, date) serves both reads.
_SCORES_SQL = """
SELECT ticker, date, altman_z_score, piotroski_score, working_capital, total_assets, retained_earnings, ebit,
       market_cap, total_liabilities, revenue, reported_currency
  FROM reference.financial_scores
 WHERE ticker = $1 AND date >= $2 AND date <= $3
 ORDER BY date
"""

_KNOWN_SQL = "SELECT EXISTS (SELECT 1 FROM reference.financial_scores WHERE ticker = $1) AS found"


class FinancialScores(_Row):
    """The scores of one ticker on one date, and the statement values that FMP used, as FMP gave them."""

    ticker: str
    date: dt.date
    altman_z_score: Decimal | None
    piotroski_score: int | None
    working_capital: Decimal | None
    total_assets: Decimal | None
    retained_earnings: Decimal | None
    ebit: Decimal | None
    market_cap: Decimal | None
    total_liabilities: Decimal | None
    revenue: Decimal | None
    reported_currency: str | None


async def financial_scores(ticker: str, start: dt.date | None = None, end: dt.date | None = None) -> list[FinancialScores]:
    """The Altman Z-score and the Piotroski score of one ticker, from start (default: the first row) to end (default:
    today in US/Eastern), oldest first. Source: FMP.

    ticker is a ticker of the platform's universe, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is
    "BRK-B"). A ticker that the table does not have raises ValueError. A ticker with no row from start to end gives an
    empty list. For about 25 companies market_cap is in another currency than the statements, and altman_z_score is
    wrong (a fault of FMP; see the module text).
    """
    end = end or today_et()
    start = start or dt.date.min
    _check_range(start, end)
    key = _ticker(ticker)
    rows = await _read(_SCORES_SQL, key, start, end) if key else []
    if not rows and (not key or not (await _read(_KNOWN_SQL, key))[0]["found"]):
        raise ValueError(f"{ticker!r} is not a ticker of reference.financial_scores")
    return [FinancialScores(**r) for r in rows]
