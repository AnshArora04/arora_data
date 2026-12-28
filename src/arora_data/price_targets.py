"""The price targets of the analysts for a company: the high, low, median and consensus target, and the count and mean
target of the last month, quarter, year and all time. Source: FMP (Financial Modeling Prep, a vendor), via
estimates.price_target_consensus and estimates.price_target_summary.

FMP data is not public: do not publish the rows.

The tables on 2026-12-19 (all rows have source 'fmp'). The main repo reads each ticker each day, thus a row is the
state on date:
- price_target_consensus (on 2026-12-28): 564,401 rows of 3,014 tickers on 214 dates from 2026-04-11 to 2026-12-28. The
  read is also at the weekend. 48 days have no row, because the read did not run (30 in April and May, 17 in July, and
  2026-11-02), and 3 days have only a part of the tickers (2026-04-13, 2026-05-14 and 2026-08-07). FMP gives no history,
  thus these days cannot be read again.
- price_target_summary: 467,898 rows of 2,981 tickers on 171 dates from 2026-06-14 to 2026-12-19.

The functions give the rows as the tables store them, oldest date first, with these rules:
- The targets are prices for each share. Their currency is not known: the tables store none, and for the companies
  with statements in another currency than USD a test against the close did not prove one (2026-12-22). Thus there is
  no quote. A currency column of FMP would make it known.
- In price_target_summary a mean target is 0, not None, when its count is 0 (246,087 rows have last_month_count 0).
  publishers is the list of the news sources of the targets; the table stores it as JSON text.
"""
from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row


class PriceTargetConsensus(_Row):
    """The high, low, median and consensus price target of one ticker as read on date."""

    ticker: str
    date: dt.date
    target_high: Decimal | None
    target_low: Decimal | None
    target_median: Decimal | None
    target_consensus: Decimal | None


class PriceTargetSummary(_Row):
    """The number of price targets and their mean for 4 lookback windows, for one ticker as read on date. A mean is 0
    when its count is 0."""

    ticker: str
    date: dt.date
    last_month_count: int | None
    last_month_avg_price_target: Decimal | None
    last_quarter_count: int | None
    last_quarter_avg_price_target: Decimal | None
    last_year_count: int | None
    last_year_avg_price_target: Decimal | None
    all_time_count: int | None
    all_time_avg_price_target: Decimal | None
    publishers: list[str] | None


def _sql(table: str, model: type[_Row]) -> str:
    # The table and the columns (the model's fields) are constants. Each table has a unique index on (ticker, date).
    return f"SELECT {', '.join(model.model_fields)} FROM estimates.{table} WHERE ticker = $1 ORDER BY date"  # noqa: S608 - constants only


_CONSENSUS_SQL = _sql("price_target_consensus", PriceTargetConsensus)
_SUMMARY_SQL = _sql("price_target_summary", PriceTargetSummary)


async def _rows(sql: str, ticker: str, kind: str) -> list[dict]:
    symbol = _ticker(ticker) or ""
    rows = await _read(sql, symbol) if symbol else []
    if not rows:
        raise ValueError(f"{ticker!r} has no stored {kind}")
    return rows


async def price_target_consensus(ticker: str) -> list[PriceTargetConsensus]:
    """The price target consensus of ticker, one row for each day of read since 2026-04-11, oldest first. Source: FMP,
    via estimates.price_target_consensus.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". A ticker with no stored row raises ValueError.
    """
    return [PriceTargetConsensus(**r) for r in await _rows(_CONSENSUS_SQL, ticker, "price target consensus")]


async def price_target_summary(ticker: str) -> list[PriceTargetSummary]:
    """The price target counts and means of ticker, one row for each day of read since 2026-06-14, oldest first.
    Source: FMP, via estimates.price_target_summary.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". A ticker with no stored row raises ValueError.
    """
    rows = await _rows(_SUMMARY_SQL, ticker, "price target summary")
    # publishers is JSON text in the table.
    return [PriceTargetSummary(**{**r, "publishers": r["publishers"] and json.loads(r["publishers"])}) for r in rows]
