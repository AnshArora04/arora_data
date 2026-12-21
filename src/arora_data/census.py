"""US manufacturing, business dynamics, public pensions and goods trade, from the US Census Bureau. Source: US Census
Bureau, via indicators.census_asm, indicators.census_bds, indicators.census_govs and indicators.census_intltrade.

This product uses the Census Bureau Data API but is not endorsed or certified by the Census Bureau. The Census
timeseries data is under CC0 1.0 (a public domain dedication).

The series are the series that these 4 tables hold. The main repo's census sources write them. Each call reads the
tables, thus a series that the main repo adds or removes needs no change here. census_series() gives the table,
dataset, name, units, frequency, category, ended flag and stale flag of each series id. These labels come from the
latest row of the series.

The datasets on 2026-11-30:
- census/asm (indicators.census_asm): the Annual Survey of Manufactures, for example "VALADD" (value added) and
  "RCPTOT" (total value of shipments). Annual, 2002 to 2021, with no 2017. "CEXTOT" (capital expenditures) stops at
  2016. The ASM ended with survey year 2021, thus its series have ended=True. Its successor is the Annual Integrated
  Economic Survey (AIES), which the tables do not hold now.
- census/bds (indicators.census_bds): the Business Dynamics Statistics, for example "JOB_CREATION_RATE" and
  "ESTABS_ENTRY". Annual, 1978 to 2023.
- census/govs_pension (indicators.census_govs): the Annual Survey of Public Pensions, for example "PP0001" (total
  contributions). Annual, 2012 to 2025. "PP0007" to "PP0011" and "PP0016" start in 2017. The year is the fiscal
  year of each government, stored as 1 January of that year.
- census/intltrade_exports_enduse and census/intltrade_imports_enduse (indicators.census_intltrade): US goods exports
  and imports by end-use category, monthly from 2010. The ids are the end-use codes: "0" (foods, feeds and beverages)
  to "6" (exports only: goods n.e.c. and reexports). The values are probably not seasonally adjusted, on a Census
  basis (the Coverage check of 2026-11-27 could not confirm this). FRED BOPGSTB is seasonally adjusted, on a
  balance-of-payments basis: do not compare the two directly.

An id can be in more than one dataset: "EMP" is in census/asm and census/bds, and "0" to "5" are in the exports and
the imports. For such an id, give dataset=. The names can also repeat ("Number of employees").

The functions give the rows as the tables store them, with these rules:
- All the values are US national values, in the units of the table: "USD millions", "count", "percent" or
  "1,000 hours".
- A value has the first day of its period: 2021 is 2021-01-01, and 2026-09 is 2026-09-01.
- A NULL value is a period with no value. The functions do not give these periods, and do not fill them.
- The main repo reads the full history on each run. Thus the revisions replace the earlier values, and the tables do
  not keep the earlier values.
- stale is True when today (US/Eastern) is after the latest date with a value plus 2 periods of the series' frequency
  plus the publication days of its dataset (_readers._stale): 120 days, and 850 days (2 years plus 120 days) for
  census/bds. For a series of an ended survey (_ENDED), ended is True and stale is None.
- census() does not serve an ended or a stale series (operator decision of 2026-12-20). For such a series it gives no
  rows and one UserWarning, for example "VALADD: ended: last value 2021-01-01; not served". The tables keep the rows.
  census_series() still gives each series with its flags.
- The functions do not give the geo column.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, cast

from arora_data import _readers
from arora_data._db import connection, fetch
from arora_data.dates import today_et

# The Census timeseries datasets are under CC0 1.0 (the license field of the Census API catalog). The Census Bureau Data
# API terms ask each service that uses the API to show this notice: "This product uses the
# Census Bureau Data API but is not endorsed or certified by the Census Bureau."
# (https://www.census.gov/data/developers/about/terms-of-service.html). The terms permit the Census Bureau name to
# identify the source, but not to imply endorsement. Data that is changed must not be shown as Census Bureau data.
# The terms also forbid a use of the data to identify a person, household or business. arora_data has no affiliation
# with the Census Bureau. This text stays in these comments and in the notebook text. The functions never give it in
# their rows.

# The labels of the latest row of each series, the first and latest dates that have a value, and the table of the
# series. The 4 tables are small (3,812 rows on 2026-11-30), thus one pass over each is fast.
_SERIES_SQL = """
SELECT * FROM (
  (SELECT DISTINCT ON (dataset, series_id) 'indicators.census_asm' AS "table", series_id, dataset,
          series_name AS name, units, frequency, category,
          min(date) FILTER (WHERE value IS NOT NULL) OVER w AS first_date,
          max(date) FILTER (WHERE value IS NOT NULL) OVER w AS latest_date
     FROM indicators.census_asm WHERE provider = 'census'
   WINDOW w AS (PARTITION BY dataset, series_id) ORDER BY dataset, series_id, date DESC)
  UNION ALL
  (SELECT DISTINCT ON (dataset, series_id) 'indicators.census_bds' AS "table", series_id, dataset,
          series_name AS name, units, frequency, category,
          min(date) FILTER (WHERE value IS NOT NULL) OVER w AS first_date,
          max(date) FILTER (WHERE value IS NOT NULL) OVER w AS latest_date
     FROM indicators.census_bds WHERE provider = 'census'
   WINDOW w AS (PARTITION BY dataset, series_id) ORDER BY dataset, series_id, date DESC)
  UNION ALL
  (SELECT DISTINCT ON (dataset, series_id) 'indicators.census_govs' AS "table", series_id, dataset,
          series_name AS name, units, frequency, category,
          min(date) FILTER (WHERE value IS NOT NULL) OVER w AS first_date,
          max(date) FILTER (WHERE value IS NOT NULL) OVER w AS latest_date
     FROM indicators.census_govs WHERE provider = 'census'
   WINDOW w AS (PARTITION BY dataset, series_id) ORDER BY dataset, series_id, date DESC)
  UNION ALL
  (SELECT DISTINCT ON (dataset, series_id) 'indicators.census_intltrade' AS "table", series_id, dataset,
          series_name AS name, units, frequency, category,
          min(date) FILTER (WHERE value IS NOT NULL) OVER w AS first_date,
          max(date) FILTER (WHERE value IS NOT NULL) OVER w AS latest_date
     FROM indicators.census_intltrade WHERE provider = 'census'
   WINDOW w AS (PARTITION BY dataset, series_id) ORDER BY dataset, series_id, date DESC)
) s
ORDER BY dataset, series_id
"""

# The datasets of surveys that ended upstream. ASM ended with survey year 2021 (Coverage check of 2026-11-27).
_ENDED = frozenset({"census/asm"})

# Days from the end of a period to its publication, when not 120. The BDS gives year Y about 2 years after Y ends:
# on 2026-11-27 the API had 2023, and 2024 gave HTTP 204 (Coverage check of 2026-11-27).
_PUBLICATION_DAYS = {"census/bds": 2 * 365 + 120}

_HINT = "Census series: use an id or name from census_series(), such as JOB_CREATION_RATE or 'Value added'"


class CensusSeries(_readers.IndicatorSeries):
    """One stored Census series, with its table, whether its survey ended, and whether its latest value is old."""

    table: str
    ended: bool
    stale: bool | None


CensusValue = _readers.IndicatorValue


async def _stored() -> list[dict[str, Any]]:
    async with connection() as conn:
        return [dict(r) for r in await fetch(conn, _SERIES_SQL)]


async def census_series(dataset: str | None = None, frequency: str | None = None) -> list[CensusSeries]:
    """Each Census series by dataset and id, with its table, name, units, frequency, category, ended and stale flags.
    Source: US Census Bureau, via the indicators.census_* tables.

    dataset (for example "census/bds") and frequency ("annual" or "monthly") keep only the series that have that
    value. A value that no stored series has raises ValueError.
    """
    today = today_et()
    stored: list[_readers.IndicatorSeries] = []
    for r in await _stored():
        ended = r["dataset"] in _ENDED
        stale = None if ended else _readers._stale(r["latest_date"], r["frequency"], today,
                                                   _PUBLICATION_DAYS.get(r["dataset"], _readers._PUBLICATION_DAYS))
        stored.append(CensusSeries(**r, ended=ended, stale=stale))
    # _select gives back items it got, thus each is a CensusSeries. No PEP 695 generic: requires-python is >=3.11.
    return cast(list[CensusSeries], _readers._select(stored, "Census", dataset, frequency))


async def census(series: str, start: dt.date, end: dt.date | None = None,
                 dataset: str | None = None) -> list[CensusValue]:
    """The values of one Census series from start to end (default: today in US/Eastern), oldest first. Source: US
    Census Bureau.

    series is the id or the name of a series from census_series(), for example "JOB_CREATION_RATE" or "value added"
    (any case). dataset (for example "census/asm") picks the series when its id or name is in more than one dataset.
    The function does not give periods with no value. An unknown series, or a series of more than one dataset
    without dataset, raises ValueError.

    An ended or a stale series gives no rows and one UserWarning that names the series, "ended" or "stale", and its
    last date with a value. The tables keep the rows.
    """
    end = end or today_et()
    _readers._check_range(start, end)
    stored = await census_series(dataset=dataset)
    key = _readers._key(series) if isinstance(series, str) else None
    datasets = sorted({s.dataset for s in stored
                       if s.series_id.lower() == key or (s.name is not None and _readers._key(s.name) == key)})
    if len(datasets) > 1:
        raise ValueError(f"{series!r} is a series of {len(datasets)} datasets: give dataset=, one of "
                         f"{', '.join(datasets)}")
    picked = _readers._resolve(series, stored, _HINT)
    if picked.ended or picked.stale:
        return _readers._hidden(picked.series_id, picked.latest_date, "ended" if picked.ended else "stale")
    values = await _readers._read_values(picked.table, picked.series_id, start, end, picked.dataset)
    return [CensusValue(series_id=picked.series_id, name=picked.name, date=v.date, value=v.value, units=picked.units)
            for v in values if v.value is not None]
