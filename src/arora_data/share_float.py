"""The free float and the shares outstanding of a stock, one row for each week, dated on its Friday. Source: FMP
(Financial Modeling Prep), via reference.share_float.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-28: about 1.3M rows, one for each symbol and date. It is not only the platform's universe: the
main repo reads FMP's list of all symbols (US and other exchanges, for example "5EA-DE") once a week since 2026-06,
and the table has about 91,000 symbols. A few symbols have older single rows (the oldest date is 1999-04-20).

THE WEEKS. FMP dates its values on different days of the week, most often on Saturday or Friday. share_float() gives
one row for each week from Monday to Sunday:
- date is the Friday of the week, also when the market was closed on that day. value_date is the date that FMP gives
  for the value: from 4 days before date to 2 days after it, or older in a filled week. It is not the day of the read.
  For a test on past dates, use value_date.
- With two values or more in a week, the newest one counts.
- There is no row with a date after today: the values of this week come when its Friday is there. When the week before
  has no stored value, its row comes then too.
- A week with no stored value, between two weeks with one, has the last value before it, and each call gives a warning
  that names these weeks. A hole of more than 26 weeks is not filled: its weeks have no row. Such a hole comes after
  an old single row. After its last value, a ticker has no more rows.
- Many weeks before 2026-12-20 are filled: until 2026-12-19 the read stopped before the end of FMP's list, and the
  order of the list changes. For the active stocks it is 35 % of the weeks (2026-12-29), most often 9 or 11 in a row,
  18 at most. FMP gives no history, thus these weeks cannot be read again. Since 2026-12-20 the read takes the full
  list.

A COPIED FLOAT. This rule comes before the weeks, on the stored rows and their own dates:
- FMP can copy the float of one ticker onto another ticker of the same company. The sign: two tickers of one company
  have exactly the same float_shares, on any date, and their outstanding_shares are more than 2 times apart. The ticker
  whose float is closest to 100 % of its outstanding_shares keeps the float.
- The other ticker gets its last good value: float_shares and free_float_pct of its newest earlier row with a good
  float, also when that row is before start. A good float is above 0, has a percent, and no other ticker of the
  company has it on any date. The outstanding_shares of its row are also 2 times apart or less from those of the day
  to fill: a float from before a large split is not used. Each call gives a warning with the weeks and the date of the
  value. outstanding_shares is always the value of the day, thus free_float_pct then belongs to the older date, not to
  value_date and the outstanding_shares beside it. The value can be old: the rule has no limit for its age.
- With no good float before it, float_shares and free_float_pct are None, and each call gives a warning with the weeks.
- Any date: FMP can date a copy some days apart from the right value, or keep an old copy for months. When the other
  ticker has the float on more than one date, the rule takes the total of its nearest date (the older of two).
- The rule compares two tickers at a time: with 3 or more, two of them can keep the same float.
- Same company: the same CIK in reference.company_profiles. The other ticker must be active in reference.tickers and
  not an ETF: an old warrant can hold a copy of the right float, and the funds of one trust share a CIK.
- The rule does not catch a wrong float when the other ticker is not in the platform's list, does not have that
  float in any row, or has no CIK or another CIK, when the two totals are 2 times apart or less, or when the error of
  FMP is of another kind. FMP often gives a preferred share or a note the float and the total of the common stock.
- The result can change with time: when the ticker with the right float is not active any more, the copies of all the
  past dates come back in the other ticker. A new row can also show that an older float is a copy.
- The rule can empty the wrong ticker: when FMP copied the float of a stock onto a smaller active security of the
  company, the copy can be closer to 100 %. Then the stock has an older float, or none, on that date.

The values:
- free_float_pct is a percent (75.5 is 75.5 %), not a fraction.
- A free_float_pct of 0 means that FMP has no float, not that no share trades: ETFs (rows to October 2026), notes and
  preferred shares. For most ETFs it is None now.
- free_float_pct is FMP's own number. It can differ from float_shares / outstanding_shares of the same row: by more
  than 1 point in 0.4 % of the rows of the active stocks (2026-12-30).
- float_shares can be larger than outstanding_shares (789 rows of the active tickers on 2026-12-28).
- float_shares and outstanding_shares are numbers of shares. FMP can change them from one week to the next with no
  corporate action (for example a free float above 80 % in one week and below 1 % in the next). For a company with 2
  share classes, FMP can give one class the float of the other. The function corrects only the case of the rule above.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from decimal import Decimal
from itertools import pairwise

from arora_data._readers import _check_range, _read, _ticker, _warn
from arora_data.catalog import _Row
from arora_data.dates import today_et

# reference.share_float is large (about 1.3M rows): read it only through its unique index on (symbol, date).
_FLOAT_SQL = """
SELECT symbol AS ticker, date, free_float_pct, float_shares, outstanding_shares
  FROM reference.share_float
 WHERE symbol = ANY($1)
 ORDER BY date
"""

# The other active tickers of the company. No row for a ticker with no CIK. cik has no index: the read of the full
# table (about 4,400 rows) takes 3 to 4 ms on the server (2026-12-29).
_COMPANY_SQL = """
SELECT p.ticker FROM reference.company_profiles p JOIN reference.tickers t ON t.ticker = p.ticker
 WHERE p.cik = (SELECT cik FROM reference.company_profiles WHERE ticker = $1) AND p.cik <> ''
   AND p.ticker <> $1 AND t.is_active AND p.is_etf IS NOT TRUE
"""
_WEEK = dt.timedelta(7)
_MAX_HOLE = 26  # weeks: a longer hole is not filled


class ShareFloat(_Row):
    """The free float and the shares outstanding of one ticker in one week. date is the Friday of the week, value_date
    the date that FMP gives for the value. When the rule finds that FMP copied the float from another ticker of the
    company, free_float_pct and float_shares are the last good value of the ticker, or None when it has none (see the
    module text)."""

    ticker: str
    date: dt.date
    value_date: dt.date
    free_float_pct: Decimal | None
    float_shares: Decimal | None
    outstanding_shares: Decimal | None


def _far_apart(total: Decimal, other: Decimal) -> bool:
    return max(total, other) > 2 * min(total, other)


def _is_copy(row: dict, stored: list[dict]) -> bool:
    """True when row has the float of another ticker of the company, on any date (see the module text)."""
    shares, total = row["float_shares"], row["outstanding_shares"]
    if not (shares and total):
        return False
    # Of each ticker with this float: the days apart and the total. For the ticker itself, that is row: 0 days.
    totals: dict[str, tuple[int, Decimal]] = {}
    for r in stored:
        days, other = abs((r["date"] - row["date"]).days), r["outstanding_shares"]
        if (r["float_shares"] == shares and other
                and (r["ticker"] not in totals or days < totals[r["ticker"]][0])):
            totals[r["ticker"]] = days, other
    return any(_far_apart(total, other) and abs(shares / total - 1) > abs(shares / other - 1)
               for _, other in totals.values())


def _friday(day: dt.date) -> dt.date:
    """The Friday of the week (Monday to Sunday) of day."""
    return day + dt.timedelta(4 - day.weekday())


def _holes(fridays: list[dt.date]) -> Iterator[tuple[dt.date, dt.date]]:
    """(the week to fill, the last week with a value before it) for each hole of 26 weeks or less."""
    for before, after in pairwise(fridays):
        weeks = (after - before) // _WEEK
        if weeks - 1 <= _MAX_HOLE:
            for n in range(1, weeks):
                yield before + n * _WEEK, before


def _floats(key: str, stored: list[dict]) -> Iterator[tuple[dict, dict | None]]:
    """Each stored row of key, oldest first, and the row that has its float: the row itself, for a copy the newest
    earlier row with a good float, or None."""
    # A float that another ticker of the company has on any date is not a good one, also when the rule keeps it.
    shared = {r["float_shares"] for r in stored if r["ticker"] != key}
    good: list[dict] = []  # the rows so far with a good float
    for r in stored:
        if r["ticker"] != key:
            continue
        total = r["outstanding_shares"]
        source: dict | None = r
        if _is_copy(r, stored):
            source = next((g for g in reversed(good) if not _far_apart(total, g["outstanding_shares"])), None)
        elif total and r["float_shares"] and r["free_float_pct"] and r["float_shares"] not in shared:
            good.append(r)
        yield r, source


def _weeks(n: int) -> str:
    return f"{n} week{'s' * (n > 1)}"


def _values(days: dict[dt.date, list[str]]) -> str:
    return "; ".join(f"the value of {day} for {', '.join(weeks)}" for day, weeks in days.items())


async def share_float(ticker: str, start: dt.date | None = None, end: dt.date | None = None) -> list[ShareFloat]:
    """The free float and the shares outstanding of one ticker, one row for each week, dated on its Friday, from start
    (default: the first week) to end (default: today in US/Eastern), oldest first. Source: FMP. start and end select on
    that Friday. value_date is the date that FMP gives for the value. A week with no stored value has the last value
    before it.
    In place of a float that the rule finds as a copy from another ticker of the company, the row has the last good
    float of the ticker, or None when it has none. Each call then gives a warning (see the module text).

    ticker is an FMP symbol, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). A ticker that
    the table does not have raises ValueError. A ticker with no week from start to end gives an empty list.
    """
    today = today_et()
    end = end or today
    start = start or dt.date.min
    _check_range(start, end)
    key = _ticker(ticker)
    others = [r["ticker"] for r in await _read(_COMPANY_SQL, key)] if key else []
    stored = await _read(_FLOAT_SQL, [key, *others]) if key else []  # all dates: the rule must not depend on the range
    if key is None or not any(r["ticker"] == key for r in stored):
        raise ValueError(f"{ticker!r} is not a ticker of reference.share_float")
    # The newest value of a week counts: the rows are oldest first.
    weeks = {day: (r, source) for r, source in _floats(key, stored) if (day := _friday(r["date"])) <= today}
    filled = dict(_holes(list(weeks)))
    rows: list[ShareFloat] = []
    last: dict[dt.date, list[str]] = {}  # the date of a value: the weeks with no stored value that get it
    older: dict[dt.date, list[str]] = {}  # the date of a good float: the weeks with a copy that get it
    empty: list[dt.date] = []
    for day in sorted(d for d in {*weeks, *filled} if start <= d <= end):
        r, source = weeks[filled.get(day, day)]
        if day in filled:
            last.setdefault(r["date"], []).append(str(day))
        if source is None:
            empty.append(day)
        elif source is not r:
            older.setdefault(source["date"], []).append(str(day))
        floats = {k: source and source[k] for k in ("free_float_pct", "float_shares")}
        rows.append(ShareFloat(**r | floats | {"date": day, "value_date": r["date"]}))
    if last:
        _warn(f"{key}: no stored value in {_weeks(sum(map(len, last.values())))}. The last value is used: "
              + _values(last), stacklevel=2)
    if older:
        _warn(f"{key}: FMP gave the float of another ticker of the company. The last good float is used: "
              + _values(older), stacklevel=2)
    if empty:
        _warn(f"{key}: no float in {_weeks(len(empty))} from {empty[0]} to {empty[-1]}: FMP gave the float of another "
              "ticker of the company", stacklevel=2)
    return rows
