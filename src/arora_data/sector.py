"""The daily P/E and the daily average price change of each stock sector, on each US exchange. Source: FMP, via
market.sector_pe_history and market.sector_performance_history.

The 2 tables have the same keys: one row for each sector, exchange and trading day, from 1999-12-02 to 2026-12-18
(219,423 rows each on 2026-12-20). The main repo wrote both tables again on 2026-12-20: FMP had revised old values,
and the rows of days with no trading are gone. FMP calculates the values from the stocks of the sector on the exchange.
The functions give the rows as the tables store them, with these rules:
- There are 11 sectors (SECTORS) and 3 exchanges (EXCHANGES). A pair starts on its first trading day in December 1999
  (NASDAQ 1999-12-02, NYSE 1999-12-07, AMEX 1999-12-13 to 1999-12-15). Some AMEX pairs have fewer days than the NYSE
  pair of the same sector.
- The row of the current day is not a result of that day: it repeats the values of the day before until the next
  nightly load (32 of 33 values in each table on 2026-12-22, Coverage T1; a fix of the main repo's job is open). Give an
  end before today to leave it out.
- pe is None when FMP gives 0 ("not applicable"): 4,196 rows. FMP gives 500 as its highest P/E: 312 rows are 500.
- average_change is in percent (1.45 is +1.45 %). The main repo stores a value above 50 or below -50 as None: 16 rows.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data._readers import _check_range, _read
from arora_data.catalog import _Row
from arora_data.dates import today_et

SECTORS = ("Basic Materials", "Communication Services", "Consumer Cyclical", "Consumer Defensive", "Energy",
           "Financial Services", "Healthcare", "Industrials", "Real Estate", "Technology", "Utilities")
EXCHANGES = ("AMEX", "NASDAQ", "NYSE")

# The index (sector, date DESC) of each table serves these reads; exchange is a filter on its rows.
_PE_SQL = """
SELECT sector, exchange, date, pe
  FROM market.sector_pe_history
 WHERE sector = $1 AND date >= $2 AND date <= $3 AND ($4::text IS NULL OR exchange = $4)
 ORDER BY date, exchange
"""
_PERFORMANCE_SQL = """
SELECT sector, exchange, date, average_change
  FROM market.sector_performance_history
 WHERE sector = $1 AND date >= $2 AND date <= $3 AND ($4::text IS NULL OR exchange = $4)
 ORDER BY date, exchange
"""


class SectorPE(_Row):
    """The P/E of one sector on one exchange on one day."""

    sector: str
    exchange: str
    date: dt.date
    pe: Decimal | None


class SectorPerformance(_Row):
    """The average price change of one sector on one exchange on one day, in percent."""

    sector: str
    exchange: str
    date: dt.date
    average_change: Decimal | None


def _key(text: object) -> str:
    return " ".join(text.split()).lower() if isinstance(text, str) else ""


async def _sector_rows(sql: str, sector: str, start: dt.date, end: dt.date | None, exchange: str | None) -> list[dict]:
    """The rows of one sector, read with sql. The sector and exchange names are in any case and spacing."""
    end = end or today_et()
    _check_range(start, end)
    name = {s.lower(): s for s in SECTORS}.get(_key(sector))
    if name is None:
        raise ValueError(f"{sector!r} is not a sector: use one of {', '.join(SECTORS)}")
    market = None if exchange is None else _key(exchange).upper()
    if market is not None and market not in EXCHANGES:
        raise ValueError(f"{exchange!r} is not an exchange: use one of {', '.join(EXCHANGES)}, or None for all")
    return await _read(sql, name, start, end, market)


async def sector_pe(sector: str, start: dt.date, end: dt.date | None = None,
                    exchange: str | None = None) -> list[SectorPE]:
    """The daily P/E of one sector from start to end (default: today in US/Eastern), by date then exchange. Source: FMP.

    sector is one of SECTORS, for example "Technology" (any case and spacing). exchange is "NASDAQ", "NYSE" or "AMEX",
    or None for all 3. pe is None when FMP gives no P/E. Another sector or exchange raises ValueError.
    """
    return [SectorPE(**r) for r in await _sector_rows(_PE_SQL, sector, start, end, exchange)]


async def sector_performance(sector: str, start: dt.date, end: dt.date | None = None,
                             exchange: str | None = None) -> list[SectorPerformance]:
    """The daily average price change of one sector in percent from start to end (default: today in US/Eastern), by
    date then exchange. Source: FMP.

    sector is one of SECTORS, for example "Technology" (any case and spacing). exchange is "NASDAQ", "NYSE" or "AMEX",
    or None for all 3. average_change is None when the value is above 50 or below -50. Another sector or exchange
    raises ValueError.
    """
    return [SectorPerformance(**r) for r in await _sector_rows(_PERFORMANCE_SQL, sector, start, end, exchange)]
