"""FMP's discounted cash flow (DCF) value of a stock against its price, one row for each date of an FMP read. Source:
FMP (Financial Modeling Prep), via reference.dcf_valuations.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-19: 84,978 rows for 3,623 tickers of the platform's universe, from 2026-04-11. The main repo
reads the value of each ticker once a week (at the weekend, about 3,350 tickers), and of about 20 tickers between.
Thus a ticker has about one row each week, on the date of the weekend read. The date is the date of the read. The
table keeps no history from before 2026-04-11.

dcf_valuations() gives the rows as the table stores them:
- dcf is FMP's DCF value of one share, from FMP's own model and inputs. It is None for 83 rows.
- stock_price is the price of one share on the date, as FMP gave it with the DCF value.
- dcf is FMP's model value and can be below 0 (about 1 row of 4 on 2026-12-20), or far from the price.
- The table has a reported_currency column, but no row has a value in it, thus the function leaves it out and cannot
  give the currency.
- No quote: the currency is not stored.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data._readers import _check_range, _read, _ticker
from arora_data.catalog import _Row
from arora_data.dates import today_et

# The unique index on (ticker, date) serves both reads.
_DCF_SQL = """
SELECT ticker, date, dcf, stock_price
  FROM reference.dcf_valuations
 WHERE ticker = $1 AND date >= $2 AND date <= $3
 ORDER BY date
"""

_KNOWN_SQL = "SELECT EXISTS (SELECT 1 FROM reference.dcf_valuations WHERE ticker = $1) AS found"


class DcfValuation(_Row):
    """FMP's DCF value of one share of one ticker on one date, and the price of the share."""

    ticker: str
    date: dt.date
    dcf: Decimal | None
    stock_price: Decimal | None


async def dcf_valuations(ticker: str, start: dt.date | None = None, end: dt.date | None = None) -> list[DcfValuation]:
    """FMP's DCF value of one share of one ticker, and the price of the share, from start (default: the first row) to
    end (default: today in US/Eastern), oldest first. Source: FMP.

    ticker is a ticker of the platform's universe, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is
    "BRK-B"). A ticker that the table does not have raises ValueError. A ticker with no row from start to end gives an
    empty list.
    """
    end = end or today_et()
    start = start or dt.date.min
    _check_range(start, end)
    key = _ticker(ticker)
    rows = await _read(_DCF_SQL, key, start, end) if key else []
    if not rows and (not key or not (await _read(_KNOWN_SQL, key))[0]["found"]):
        raise ValueError(f"{ticker!r} is not a ticker of reference.dcf_valuations")
    return [DcfValuation(**r) for r in rows]
