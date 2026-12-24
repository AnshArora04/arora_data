"""US crop and livestock production, yields and prices, from the USDA National Agricultural Statistics Service (NASS).
Source: USDA NASS Quick Stats, via indicators.usda.

The series are the series that indicators.usda holds. The main repo's usda source writes them. Each call reads the
table, thus a new series needs no change here. usa_usda_series() gives the dataset, name, units, frequency and category of
each series id. These labels come from the latest row of the series. The ids are the NASS "short_desc" text, for
example "CORN, GRAIN - PRICE RECEIVED, MEASURED IN $ / BU". The id of a NASS form other than "YEAR" ends in its form,
for example "CORN, GRAIN - PRICE RECEIVED, MEASURED IN $ / BU | MONTHLY". An id is in one dataset only. The names are
shorter, for example "Corn price received".

The datasets on 2026-12-09 (95 series in 38 datasets):
- usda/corn, usda/soybeans, usda/wheat, usda/cotton, usda/cattle, usda/hogs and usda/milk: one for each commodity,
  for example its production, yield, acreage, price received, slaughter, crush and corn for fuel alcohol. All are
  annual, in the NASS calendar-year form ("YEAR").
- usda/corn_price, usda/soybeans_price, usda/wheat_price, usda/cotton_price, usda/calves_price, usda/hogs_price and
  usda/milk_price: the price received in 2 forms. The " | MONTHLY" series (frequency "monthly") start from 1908 to
  1913, and milk in 1980. The " | MARKETING YEAR" series (frequency "annual") are the marketing-year averages.
- usda/corn_stocks, usda/soybeans_stocks and usda/wheat_stocks: grain stocks on 1 Mar, 1 Jun, 1 Sep and 1 Dec
  (" | POINT IN TIME", frequency "point_in_time").
- usda/hogs_inventory, usda/hogs_breeding_inventory, usda/hogs_market_inventory, usda/cattle_inventory,
  usda/milk_cows_inventory, usda/cattle_on_feed and usda/cattle_on_feed_total: head counts on the NASS survey dates
  (frequency "point_in_time"). Cattle on feed is monthly, for feedlots of 1,000 or more head. Cattle on feed total
  is for all feedlots, on 1 Jan and 1 Jul.
- usda/cattle_price, usda/steers_heifers_price, usda/hogs_slaughter, usda/milk_production, usda/soybeans_crush and
  usda/corn_fuel_alcohol: other monthly series (" | MONTHLY"): the price of cattle and of steers and heifers of 500 lb
  or more, the commercial hog slaughter, the milk production, the soybean crush and the corn for fuel alcohol.
- usda/<crop>_production_forecast and usda/<crop>_yield_forecast for corn, soybeans, wheat and cotton: the NASS Crop
  Production forecasts (" | <MON> FORECAST", for example " | AUG FORECAST", frequency "annual"). Each forecast month
  is one series. The months: corn and soybeans AUG to NOV; wheat JUL and AUG (the wheat yield also SEP, only for
  1990 to 1999); cotton AUG to DEC and JAN. The JAN forecast of a crop year comes in January of the next year: on
  2026-12-09 the latest JAN forecast is of 2025. Some years have no forecast for a month, for example no OCT forecast
  of the corn production for 2013 and 2025.
usa_usda_series(dataset=..., frequency=...) gives only the series of one dataset or one frequency.

The functions give the rows as the table stores them, with these rules:
- All the values are US national values, from the NASS surveys.
- An annual value (the NASS forms "YEAR", "MARKETING YEAR" and "<MON> FORECAST") has the first day of its year: 2025
  is 2025-01-01. A forecast value is the forecast of that crop year, made in that month. A
  monthly value has the first day of its month. A point_in_time value has the date of its survey, the first day of
  a month ("FIRST OF SEP" is 1 September).
- A calendar-year price is the average of the calendar year. A marketing-year price is the average of the crop's
  marketing year, which starts in another month (corn and soybeans 1 Sep, wheat 1 Jun). It has 1 Jan of the year
  of its NASS label.
- The values are in the NASS units, for example "$/BU", "$/CWT" (dollars per hundredweight), "$/LB", "ACRES", "BU",
  "BU/ACRE", "LB", "LB/ACRE", "480 LB BALES", "HEAD" and "TONS".
- The calendar-year prices start in 1996, and the hog price in 1988. NASS has no calendar-year price before that.
- "HOGS - INVENTORY" has only 2 values (2024 and 2025), because NASS gives the calendar-year form only for those
  years. The hog inventory on the survey dates is "HOGS - INVENTORY | POINT IN TIME", from 1866.
- "MILK - PRODUCTION, MEASURED IN LB | MONTHLY" has no months for April to December 1982 and for 1986 to 1997. NASS
  gives only quarter totals for these years, and the table does not hold quarter totals. The annual series "MILK -
  PRODUCTION, MEASURED IN LB" has these years (Coverage proof of 2026-12-04).
- The values of the current year are NASS estimates. NASS revises them, and the main repo then writes over the earlier
  values. The table does not keep the earlier values.
- A NULL value is a year with no NASS value. The functions do not give these years, and do not fill them.
- The functions do not give the geo column.
- The main repo can add more series, datasets and frequencies. The functions read them with no change here.
- stale is True when today (US/Eastern) is after the end of the period AFTER the latest period with a value plus a
  release lag (_readers._deadline, Control 2026-12-21): for an annual series (also a marketing-year price and a
  forecast) 18 months after 12-31 of the next year, and for a monthly series 90 days after the last day of the next
  month.
  usa_usda_series() gives the stale flag of each series. A point_in_time series has stale None, because its survey
  dates are not one fixed period.
- usa_usda() does not serve a stale series (operator decision of 2026-12-20). For a stale series it gives no rows and
  one UserWarning, for example "WHEAT - YIELD, MEASURED IN BU / ACRE | SEP FORECAST: stale: last value 1999-01-01;
  not served". The table keeps the rows. A series with stale None is served. On 2026-12-20 that SEP forecast is
  the only stale series (NASS gave it only for 1990 to 1999).
"""
from __future__ import annotations

import datetime as dt
from typing import cast

from arora_data import _readers

# The NASS API terms ask each service that uses the API to show this notice: "This product uses the NASS API but is
# not endorsed or certified by NASS." (https://quickstats.nass.usda.gov/api). NASS asks for an acknowledgment of
# USDA-NASS as the source. Most NASS data is public domain. arora_data has no affiliation with USDA or NASS.
# This text stays in these comments and in the notebook text. The functions never give it in their rows.

_TABLE = "indicators.usda"

# The labels of the latest row of each series, and the first and latest dates that have a value. A skip scan
# finds each (dataset, series_id) pair with one index probe. A cold read needs about 110 pages of the table: one pass
# over all its rows needs 1,045 (2026-12-22), and sometimes hit the 5 s statement timeout of _db on a busy database.
_SERIES_SQL = """
WITH RECURSIVE s AS (
    (SELECT dataset, series_id FROM indicators.usda WHERE provider = 'usda' ORDER BY dataset, series_id LIMIT 1)
    UNION ALL
    SELECT n.dataset, n.series_id FROM s
     CROSS JOIN LATERAL (SELECT dataset, series_id FROM indicators.usda o
                          WHERE o.provider = 'usda' AND (o.dataset, o.series_id) > (s.dataset, s.series_id)
                          ORDER BY dataset, series_id LIMIT 1) n
)
SELECT s.series_id, s.dataset, l.series_name AS name, l.units, l.frequency, l.category,
       f.date AS first_date, z.date AS latest_date
  FROM s
 CROSS JOIN LATERAL (SELECT series_name, units, frequency, category FROM indicators.usda o
                      WHERE o.provider = 'usda' AND o.dataset = s.dataset AND o.series_id = s.series_id
                      ORDER BY date DESC LIMIT 1) l
  LEFT JOIN LATERAL (SELECT date FROM indicators.usda o
                      WHERE o.provider = 'usda' AND o.dataset = s.dataset AND o.series_id = s.series_id
                        AND value IS NOT NULL ORDER BY date LIMIT 1) f ON true
  LEFT JOIN LATERAL (SELECT date FROM indicators.usda o
                      WHERE o.provider = 'usda' AND o.dataset = s.dataset AND o.series_id = s.series_id
                        AND value IS NOT NULL ORDER BY date DESC LIMIT 1) z ON true
 ORDER BY s.series_id, s.dataset
"""

_HINT = "USDA series: use an id or name from usa_usda_series(), such as 'Corn price received'"


UsdaSeries = _readers.StaleSeries
UsdaValue = _readers.IndicatorValue


async def usa_usda_series(dataset: str | None = None, frequency: str | None = None) -> list[UsdaSeries]:
    """Each USDA NASS series by id, with its dataset, name, units, frequency, category and stale flag. Source: USDA
    NASS Quick Stats, via indicators.usda.

    dataset (for example "usda/corn") and frequency ("annual", "monthly" or "point_in_time" on 2026-12-04) keep only
    the series that have that value. A value that no stored series has raises ValueError.
    """
    stored: list[_readers.IndicatorSeries] = [*await _readers._stale_series(_SERIES_SQL)]
    # _select gives back items it got, thus each is a UsdaSeries.
    return cast(list[UsdaSeries], _readers._select(stored, "USDA", dataset, frequency))


async def usa_usda(series: str, start: dt.date, end: dt.date | None = None) -> list[UsdaValue]:
    """The values of one USDA NASS series from start to end (default: today in US/Eastern), oldest first. Source: USDA
    NASS Quick Stats.

    series is the id or the name of a series from usa_usda_series(), for example "CORN, GRAIN - PRICE RECEIVED, MEASURED
    IN $ / BU" or "corn price received" (any case). An annual value has the first day of its year, and a monthly or
    point_in_time value the first day of its month. The function does not give periods with no value. An unknown
    series, or a name of two series, raises ValueError. A stale series gives no rows and one UserWarning that names the
    series and its last date with a value. The table keeps the rows.
    """
    return await _readers._indicator(_TABLE, usa_usda_series, _HINT, series, start, end)
