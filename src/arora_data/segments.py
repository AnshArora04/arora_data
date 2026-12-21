"""The revenue of a company by segment for each fiscal year: by product line and by geographic area. Source: FMP
(Financial Modeling Prep, a vendor), via fundamentals.revenue_segments.

FMP data is not public: do not publish the rows.

The table on 2026-12-19 (all rows have source 'fmp'): 123,597 rows of 2,741 tickers, fiscal years 2009 to 2026, dates
from 2009-12-31 to 2026-10-31. segment_type is "product" (2,586 tickers) or "geographic" (1,720 tickers).

The function gives the rows as the table stores them, oldest fiscal year first, then by segment_type and segment_name,
with these rules:
- revenue can be None (no row on 2026-12-19). The table has no currency column. 1,438 rows have a negative revenue (for example an
  elimination between segments).
- segment_name is the name of the filing (for example "Americas Segment", "iPhone"), thus a name can change from
  year to year. The segments of one year and type do not always add up to the total revenue.
- date is the end of the fiscal year. In 32 (ticker, fiscal_year, segment_type) groups the rows have two dates.
- No quote: the table stores no currency.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Literal

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

SegmentType = Literal["product", "geographic"]
SEGMENT_TYPES: tuple[str, ...] = ("product", "geographic")

# The unique index is (ticker, fiscal_year, segment_type, segment_name). $2 NULL means both segment types.
_SQL = """
SELECT ticker, fiscal_year, date, segment_type, segment_name, revenue
  FROM fundamentals.revenue_segments
 WHERE ticker = $1 AND ($2::text IS NULL OR segment_type = $2)
 ORDER BY fiscal_year, segment_type, segment_name
"""


class RevenueSegment(_Row):
    """The revenue of one segment of one ticker in one fiscal year. date is the end of the fiscal year."""

    ticker: str
    fiscal_year: int
    date: dt.date
    segment_type: str
    segment_name: str
    revenue: Decimal | None


async def revenue_segments(ticker: str, segment_type: SegmentType | None = None) -> list[RevenueSegment]:
    """The revenue of ticker by segment, oldest fiscal year first. Source: FMP, via fundamentals.revenue_segments.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". segment_type is "product", "geographic" or None
    (default: both). Another segment_type, or a ticker with no stored row of that type, raises ValueError.
    """
    if segment_type is not None and segment_type not in SEGMENT_TYPES:
        raise ValueError(f"segment_type must be one of {', '.join(SEGMENT_TYPES)} or None, not {segment_type!r}")
    symbol = _ticker(ticker) or ""
    rows = await _read(_SQL, symbol, segment_type) if symbol else []
    if not rows:
        raise ValueError(f"{ticker!r} has no stored {segment_type or 'product or geographic'} revenue segments")
    return [RevenueSegment(**r) for r in rows]
