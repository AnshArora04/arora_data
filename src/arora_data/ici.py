"""US money market fund total net assets each week, from the Investment Company Institute. Source: Investment Company
Institute (ICI), Money Market Fund Assets (https://www.ici.org/research/stats/mmf), via indicators.ici.

ICI data is for internal use only. The ICI terms permit storage for personal use only, and a reuse or a public display
needs the permission of ICI (https://www.ici.org/copyright-and-linking-policies). Thus the public outputs of arora_data
(the notebook, the tests and the docs) show synthetic data only, and only an internal run with ARORA_REAL_DATA=1 reads
the real values.

The series are the series that indicators.ici holds. The main repo loads them from the ICI weekly file by hand. Each
call reads the table, thus a series that the main repo adds or removes needs no change here. ici_series() gives the
dataset, name, units, frequency, category, block, fund category and stale flag of each series id. These labels come
from the latest row of the series.

The dataset on 2026-11-28: "mmf_assets", 18 weekly series. An id is "<block>.<category>":
- the block is "all" (all funds), "institutional" or "retail";
- the category is "total", "tax_exempt", "government", "government_treasury_repo", "government_treasury_agency" or
  "prime". "government" is the sum of its 2 parts, and "total" is the sum of "tax_exempt", "government" and "prime".

The functions give the rows as the table stores them, with these rules:
- The values are US totals in USD millions, rounded by ICI to whole millions. Thus a sum of the parts can differ from
  the total by 1, and institutional plus retail can differ from all by 1.
- The date of a value is the last day of its ICI week. This is usually a Wednesday, but a holiday week can end on a
  Tuesday. The functions do not move a date to a fixed weekday.
- The ICI file holds only the latest 20 weeks, and the main repo does not load revisions to older weeks.
- stale is True when today (US/Eastern) is more than 52 days after the latest date with a value (the last day of its
  week): the next week ends 7 days later, plus the weekly lag of 45 days of the shared rule (_readers._deadline,
  Control 2026-12-21). ICI publishes each week 1 or 2 days after the week ends, thus a stale series misses about 7
  releases.
- ici() does not serve a stale series (operator decision of 2026-12-20). For a stale series it gives no rows and one
  UserWarning, for example "retail.total: stale: last value 2026-01-07; not served" (a made-up date). The table keeps
  the rows.
- The functions do not give the geo column.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, cast

from arora_data import _readers
from arora_data._db import connection, fetch
from arora_data.dates import today_et

# ICI terms (https://www.ici.org/copyright-and-linking-policies): storage for personal use only, a citation with
# attribution to ICI and its URL, no mirror of ICI data on another server, and a reuse only with the permission of
# ICI. The operator decided on 2026-11-27: the real values are for internal use only, and the public outputs are
# synthetic (notebooks/_synthetic.py). This text stays in these comments and in the notebook text. The functions never
# give it in their rows.

# The labels of the latest row of each series, and the first and latest dates that have a value.
_SERIES_SQL = """
SELECT DISTINCT ON (dataset, series_id) series_id, dataset, series_name AS name, units, frequency, category,
       min(date) FILTER (WHERE value IS NOT NULL) OVER w AS first_date,
       max(date) FILTER (WHERE value IS NOT NULL) OVER w AS latest_date
  FROM indicators.ici WHERE provider = 'ici'
WINDOW w AS (PARTITION BY dataset, series_id)
 ORDER BY dataset, series_id, date DESC
"""


_HINT = "ICI series: use an id or name from ici_series(), such as retail.total or all.prime"


class IciSeries(_readers.IndicatorSeries):
    """One stored ICI series, with the 2 parts of its id and whether its latest value is old."""

    block: str
    fund_category: str
    stale: bool | None


IciValue = _readers.IndicatorValue


async def _stored() -> list[dict[str, Any]]:
    async with connection() as conn:
        return [dict(r) for r in await fetch(conn, _SERIES_SQL)]


async def ici_series(dataset: str | None = None, frequency: str | None = None) -> list[IciSeries]:
    """Each ICI series by dataset and id, with its name, units, frequency, category, block, fund category and stale
    flag. Source: Investment Company Institute (ICI), via indicators.ici.

    dataset (for example "mmf_assets") and frequency ("weekly") keep only the series that have that value. A value that
    no stored series has raises ValueError.
    """
    today = today_et()
    stored: list[_readers.IndicatorSeries] = []
    for r in await _stored():
        block, _, fund_category = r["series_id"].partition(".")
        latest = r["latest_date"]
        stale = _readers._overdue(latest, r["frequency"], today, r["series_id"])
        stored.append(IciSeries(**r, block=block, fund_category=fund_category, stale=stale))
    # _select gives back items it got, thus each is an IciSeries. No PEP 695 generic: requires-python is >=3.11.
    return cast(list[IciSeries], _readers._select(stored, "ICI", dataset, frequency))


async def ici(series: str, start: dt.date, end: dt.date | None = None) -> list[IciValue]:
    """The values of one ICI series from start to end (default: today in US/Eastern), oldest first.
    Source: Investment Company Institute (ICI). ICI data is for internal use only: do not publish the values.

    series is the id or the name of a series from ici_series(), for example "retail.total" or "all.prime" (any case).
    The function does not give weeks with no value. An unknown series raises ValueError. A stale series gives no rows
    and one UserWarning that names the series and its last date with a value. The table keeps the rows.
    """
    end = end or today_et()
    _readers._check_range(start, end)
    picked = _readers._resolve(series, await ici_series(), _HINT)
    if picked.stale:
        return _readers._hidden(picked.series_id, picked.latest_date, "stale")
    values = await _readers._read_values("indicators.ici", picked.series_id, start, end, picked.dataset)
    return [IciValue(series_id=picked.series_id, name=picked.name, date=v.date, value=v.value, units=picked.units)
            for v in values if v.value is not None]
