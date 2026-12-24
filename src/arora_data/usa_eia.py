"""US energy prices, production, petroleum stocks and natural gas storage, from the U.S. Energy Information
Administration (EIA). Source: EIA, via indicators.eia.

The series are the series that indicators.eia holds. The main repo's eia_* sources write them. Each call reads the
table, thus a new series needs no change here. usa_eia_series() gives the dataset, name, units, frequency and category of
each series id. These labels come from the latest row of the series. The ids are the EIA series ids, for example
"RWTC" (WTI crude spot, Cushing) or "WCESTUS1" (US crude oil stocks excluding the SPR).

The datasets are the EIA routes that the main repo reads:
- monthly: eia/petroleum_spot (crude and product spot prices), eia/natgas (Henry Hub spot) and eia/crude_production.
- weekly: eia/weekly_petroleum_stocks, eia/weekly_refinery_utilization and eia/weekly_product_supplied (from the
  Weekly Petroleum Status Report), and eia/weekly_gas_storage (Lower 48 and its 5 regions).
usa_eia_series(dataset=..., frequency=...) gives only the series of one dataset or one frequency.

The functions give the rows as the table stores them, with these rules:
- The values are in the EIA units, for example "$/BBL", "$/GAL", "$/MMBtu", "MBBL" (thousand barrels), "MBBL/D"
  (thousand barrels per day), "BCF" (billion cubic feet) and "%".
- A monthly value has the first day of its month: 2026-10 is 2026-10-01.
- A weekly value has the last day of its week, as EIA gives it.
- A NULL value is a period with no EIA value. The functions do not give these periods, and do not fill them.
- The main repo reads the full history on each run. Thus the EIA revisions replace the earlier values.
- The functions do not give the geo column.
- Other tables hold some EIA data. fred() gives the FRED copies, for example DCOILWTICO (daily WTI) and DHHNGSP
  (daily Henry Hub). commodities() gives the futures. usa_eia() reads only indicators.eia.
- stale is True when today (US/Eastern) is after the end of the period AFTER the latest period with a value plus a
  release lag (_readers._deadline, Control 2026-12-21): for a monthly series 90 days after the last day of the next
  month, and for a weekly series 45 days after the stored date (the last day of the week) plus 7 days. A series with an
  unknown frequency has stale None and is served. usa_eia_series() gives the stale flag of each series.
- usa_eia() does not serve a stale series (operator decision of 2026-12-20). For a stale series it gives no rows and
  one UserWarning, for example "RWTC: stale: last value 2025-01-01; not served". The table keeps the rows.
"""
from __future__ import annotations

import datetime as dt
from typing import cast

from arora_data import _readers

# EIA data is public domain (a US government work). EIA asks for an acknowledgment with the publication date, for
# example: "Source: U.S. Energy Information Administration (Oct 2008)". The EIA reuse page is
# https://www.eia.gov/about/copyrights_reuse.php. arora_data has no affiliation with EIA, and EIA does not endorse it.
# This text stays in these comments and in the notebook text. The functions never give it in their rows.

_TABLE = "indicators.eia"

# The labels of the latest row of each series, and the first and latest dates that have a value. A skip scan
# finds each (dataset, series_id) pair with one index probe. A cold read needs about 30 pages of the table: one pass
# over all its rows needs 1,088 (2026-12-22), and sometimes hit the 5 s statement timeout of _db on a busy database.
_SERIES_SQL = """
WITH RECURSIVE s AS (
    (SELECT dataset, series_id FROM indicators.eia WHERE provider = 'eia' ORDER BY dataset, series_id LIMIT 1)
    UNION ALL
    SELECT n.dataset, n.series_id FROM s
     CROSS JOIN LATERAL (SELECT dataset, series_id FROM indicators.eia o
                          WHERE o.provider = 'eia' AND (o.dataset, o.series_id) > (s.dataset, s.series_id)
                          ORDER BY dataset, series_id LIMIT 1) n
)
SELECT s.series_id, s.dataset, l.series_name AS name, l.units, l.frequency, l.category,
       f.date AS first_date, z.date AS latest_date
  FROM s
 CROSS JOIN LATERAL (SELECT series_name, units, frequency, category FROM indicators.eia o
                      WHERE o.provider = 'eia' AND o.dataset = s.dataset AND o.series_id = s.series_id
                      ORDER BY date DESC LIMIT 1) l
  LEFT JOIN LATERAL (SELECT date FROM indicators.eia o
                      WHERE o.provider = 'eia' AND o.dataset = s.dataset AND o.series_id = s.series_id
                        AND value IS NOT NULL ORDER BY date LIMIT 1) f ON true
  LEFT JOIN LATERAL (SELECT date FROM indicators.eia o
                      WHERE o.provider = 'eia' AND o.dataset = s.dataset AND o.series_id = s.series_id
                        AND value IS NOT NULL ORDER BY date DESC LIMIT 1) z ON true
 ORDER BY s.series_id, s.dataset
"""

_HINT = "EIA series: use an id or name from usa_eia_series(), such as RWTC or 'WTI crude spot (Cushing)'"


EiaSeries = _readers.StaleSeries
EiaValue = _readers.IndicatorValue


async def usa_eia_series(dataset: str | None = None, frequency: str | None = None) -> list[EiaSeries]:
    """Each EIA series by id, with its dataset, name, units, frequency, category and stale flag. Source: U.S. Energy
    Information Administration, via indicators.eia.

    dataset (for example "eia/weekly_gas_storage") and frequency ("monthly" or "weekly") keep only the series that
    have that value. A value that no stored series has raises ValueError.
    """
    stored: list[_readers.IndicatorSeries] = [*await _readers._stale_series(_SERIES_SQL)]
    # _select gives back items it got, thus each is an EiaSeries.
    return cast(list[EiaSeries], _readers._select(stored, "EIA", dataset, frequency))


async def usa_eia(series: str, start: dt.date, end: dt.date | None = None) -> list[EiaValue]:
    """The values of one EIA series from start to end (default: today in US/Eastern), oldest first. Source: U.S.
    Energy Information Administration.

    series is the id or the name of a series from usa_eia_series(), for example "RWTC" or "working gas in storage, lower
    48" (any case). The function does not give periods with no value. An unknown series, or a name of two series,
    raises ValueError. A stale series gives no rows and one UserWarning that names the series and its last date with a
    value. The table keeps the rows.
    """
    return await _readers._indicator(_TABLE, usa_eia_series, _HINT, series, start, end)
