"""The two readers every series function calls, one for daily price bars and one for single values, the
id-or-name lookup fred() and the indicators.* functions share, and the series list and read every indicators.*
function shares.

Private: apps call the named series functions, never these. Table and column names come only
from the constants below; caller input reaches SQL only as $n parameters.
"""
from __future__ import annotations

import calendar
import datetime as dt
import sys
import warnings
from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from arora_data._db import connection, fetch
from arora_data.catalog import SERIES, _Row
from arora_data.dates import today_et

# Price table: the SQL that reads it, without its WHERE (only the commodity table has a currency).
_PRICE_TABLES: dict[str, str] = {
    "commodities.prices":
        "SELECT date, open, high, low, close, volume, currency::text AS currency FROM commodities.prices ",
    "crypto.prices":
        "SELECT date, open, high, low, close, volume, NULL::text AS currency FROM crypto.prices ",
    "equity_indexes.prices":
        "SELECT date, open, high, low, close, volume, NULL::text AS currency FROM equity_indexes.prices ",
    "forex.prices":
        "SELECT date, open, high, low, close, volume, NULL::text AS currency FROM forex.prices ",
}

# Value table: the provider value its index starts with, or None outside indicators.*. Every value table carries
# units and frequency on every row; the price tables carry neither.
_VALUE_TABLES: dict[str, str | None] = {
    "macro.observations": None,
    "indicators.bea": "bea",
    "indicators.bls": "bls",
    "indicators.census_asm": "census",
    "indicators.census_bds": "census",
    "indicators.census_govs": "census",
    "indicators.census_intltrade": "census",
    "indicators.dbnomics": "dbnomics",
    "indicators.eia": "eia",
    "indicators.ici": "ici",
    "indicators.nyfed": "nyfed",
    "indicators.ofr": "ofr",
    "indicators.treasury_fiscal": "treasury_fiscal",
    "indicators.usda": "usda",
}


class PriceBar(_Row):
    date: dt.date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int | None
    currency: str | None


class Value(_Row):
    date: dt.date
    value: Decimal | None
    units: str | None
    frequency: str | None


def _warn(text: str, stacklevel: int) -> None:
    """warnings.warn(text, stacklevel=stacklevel), but on each call. Python shows the same text one time for each line of
    code, thus only one time for all the calls in a loop or through arora_data.sync. The user's filters still apply."""
    caller = sys._getframe(stacklevel)
    warnings.warn_explicit(text, UserWarning, caller.f_code.co_filename, caller.f_lineno,
                           module=caller.f_globals.get("__name__"))  # for a filter of the user on a module


def _check_range(start: date, end: date) -> None:
    if start > end:
        raise ValueError("start must be on or before end")


def _ticker(ticker: object) -> str | None:
    """The stored form of a ticker: no spaces at the ends, upper case, "." as "-" ("brk.b" is "BRK-B"). None for a
    value that is not a str."""
    return ticker.strip().upper().replace(".", "-") if isinstance(ticker, str) else None


def _tickers(ticker: object) -> list:
    """The ticker, or the list of tickers, that a caller gave, as a list. Another collection (a tuple, a set, a table
    column) raises TypeError, because it would look like one ticker that is not stored."""
    if isinstance(ticker, list):
        return ticker
    if isinstance(ticker, Iterable) and not isinstance(ticker, str):
        raise TypeError(f"ticker must be a str or a list, not {type(ticker).__name__}")
    return [ticker]


def _ticker_forms(ticker: str) -> list[str]:
    """The forms in which the sources write a share class: "BRK-B", "BRK.B" and "BRK/B"."""
    key = ticker.strip().upper().replace(".", "-").replace("/", "-")
    return [key] if "-" not in key else [key, key.replace("-", "."), key.replace("-", "/")]


async def _read(sql: str, *args: object) -> list[dict]:
    """The rows of one SQL query, as dicts. Caller input reaches the SQL only as $n parameters."""
    async with connection() as conn:
        return [dict(r) for r in await fetch(conn, sql, *args)]


def _key(text: str) -> str:
    return " ".join(text.split()).lower()


def _resolve(series: str, stored: list, hint: str, id: str = "series_id", name: str = "name"):
    """The one stored item whose id, or else name, is series in any case and spacing. id and name are its
    attributes' names; hint ends the error."""
    key = _key(series) if isinstance(series, str) else None
    found = ([s for s in stored if getattr(s, id).lower() == key]
             or [s for s in stored if getattr(s, name) is not None and _key(getattr(s, name)) == key])
    if len(found) == 1:
        return found[0]
    if found:
        raise ValueError(f"{series!r} names {len(found)} series: use an id, one of {', '.join(getattr(s, id) for s in found)}")
    raise ValueError(f"{series!r} is not a stored {hint}")


def _filter(table: str, key: str, dataset: str | None) -> tuple[str, list[str]]:
    """WHERE clause and its arguments for one series, matching the start of the table's index."""
    if table not in _PRICE_TABLES and table not in _VALUE_TABLES:
        raise ValueError(f"{table} is not a series table")
    provider = _VALUE_TABLES.get(table)
    if (provider is None) != (dataset is None):
        raise ValueError(f"{table} {'needs' if provider else 'has no'} dataset")
    # The column names are constants from SERIES.
    if provider is None:
        return f"{SERIES[table][0]} = $1", [key]
    return "provider = $1 AND dataset = $2 AND series_id = $3", [provider, dataset, key]


def _in_range(where: str, n: int) -> str:
    return f"WHERE {where} AND date >= ${n + 1} AND date <= ${n + 2} ORDER BY date"


async def _read_prices(table: str, symbol: str, start: date, end: date) -> list[PriceBar]:
    """Daily bars for one symbol, oldest first."""
    if table not in _PRICE_TABLES:
        raise ValueError(f"{table} is not a price table")
    where, args = _filter(table, symbol, None)
    _check_range(start, end)
    async with connection() as conn:
        rows = await fetch(conn, _PRICE_TABLES[table] + _in_range(where, len(args)), *args, start, end)
    return [PriceBar(**dict(r)) for r in rows]


async def _read_values(table: str, key: str, start: date, end: date, dataset: str | None = None) -> list[Value]:
    """One series' values, oldest first. indicators.* tables need dataset, because keys repeat across datasets."""
    if table not in _VALUE_TABLES:
        raise ValueError(f"{table} is not a value table")
    where, args = _filter(table, key, dataset)
    _check_range(start, end)
    # table is a constant from _VALUE_TABLES.
    sql = f"SELECT date, value, units, frequency FROM {table} "
    async with connection() as conn:
        rows = await fetch(conn, sql + _in_range(where, len(args)), *args, start, end)
    return [Value(**dict(r)) for r in rows]


async def _latest(table: str, key: str, dataset: str | None) -> tuple[date | None, str | None]:
    """The series' latest date and that row's frequency label (None for price tables), via the index."""
    where, args = _filter(table, key, dataset)
    frequency = "frequency" if table in _VALUE_TABLES else "NULL::text"
    # table is a constant: _filter rejects anything else.
    sql = f"SELECT date, {frequency} AS frequency FROM {table} WHERE {where} ORDER BY date DESC LIMIT 1"
    async with connection() as conn:
        rows = await fetch(conn, sql, *args)
    return (rows[0]["date"], rows[0]["frequency"]) if rows else (None, None)


class IndicatorSeries(_Row):
    """One stored indicators.* series. The dates are its first and latest with a value."""

    series_id: str
    dataset: str
    name: str | None
    units: str | None
    frequency: str | None
    category: str | None
    first_date: dt.date | None
    latest_date: dt.date | None


class IndicatorValue(_Row):
    """One indicators.* series' value for one period, in its units."""

    series_id: str
    name: str | None
    date: dt.date
    value: Decimal
    units: str | None


async def _indicator_series(sql: str) -> list[IndicatorSeries]:
    """The series list one indicators.* module's constant sql returns."""
    async with connection() as conn:
        return [IndicatorSeries(**dict(r)) for r in await fetch(conn, sql)]


def _select(stored: list[IndicatorSeries], label: str, dataset: str | None, frequency: str | None) -> list[IndicatorSeries]:
    """The stored series that have the given dataset and frequency; None keeps all. A value that no stored series has
    raises ValueError, with label (for example "EIA") in the message."""
    picked = stored
    for field, want in (("dataset", dataset), ("frequency", frequency)):
        if want is None:
            continue
        # The values of all the series, thus a frequency that the dataset does not have gives [], not an error.
        known = sorted({getattr(s, field) for s in stored} - {None})
        if want not in known:
            raise ValueError(f"{want!r} is not a stored {label} {field}: use one of {', '.join(known)}")
        picked = [s for s in picked if getattr(s, field) == want]
    return picked


# The length of one period: (months, days).
_PERIOD = {"daily": (0, 1), "weekly": (0, 7), "monthly": (1, 0), "quarterly": (3, 0), "annual": (12, 0)}
_PUBLICATION_DAYS = 120
_SATURDAY = 5  # date.weekday() of Saturday: Monday is 0


def _add_months(day: dt.date, months: int) -> dt.date:
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return dt.date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def _stale(latest: dt.date | None, frequency: str | None, today: dt.date,
           publication_days: int = _PUBLICATION_DAYS) -> bool | None:
    """True when today is after latest plus 2 periods of frequency plus publication_days (default 120). None when the
    series has no value or a frequency that _PERIOD does not have. Only usa_census keeps this rule; the other modules
    use _overdue (Control, 2026-12-20)."""
    if latest is None or frequency not in _PERIOD:
        return None
    months, days = _PERIOD[frequency]
    deadline = _add_months(latest, 2 * months) + dt.timedelta(days=2 * days + publication_days)
    return today > deadline


# The release lag after the end of the next period, as (months, days), for each frequency (Control, 2026-12-20). A
# daily series has a lag of business days instead.
_MARGIN = {"weekly": (0, 45), "monthly": (0, 90), "quarterly": (0, 120), "annual": (18, 0)}
_DAILY_BUSINESS_DAYS = 10
_MONTHS = {"monthly": 1, "quarterly": 3, "annual": 12}
# A series whose source publishes later than the lag of its frequency (Control, 2026-12-20 and 12-21): its stored id ->
# (the lag after the end of the next period, reason). The lag is in business days for a daily series, else in days.
_H10 = "Fed H.10 is a weekly release"
_RELEASE_LAG = {
    "WRMFNS": (60, "Fed H.6 is a monthly release"),
    **{s: (20, _H10) for s in ("DEXCHUS", "DEXINUS", "DEXKOUS", "DEXMXUS", "DTWEXAFEGS", "DTWEXBGS", "THREEFYTP10")},
    "D.U2.EUR.4F.KR.DFR.LEV": (20, "weekly DBnomics run"),
    **{s: (20, "EIA spot prices: weekly update") for s in ("DCOILWTICO", "DHHNGSP")},
    "Q.U2._T.N._TR.TVAL.4D0.TB.N.IX": (180, "ECB quarterly release about 6 months after the quarter"),
    "Q.U2.EUR.4F.CR.DCGDPG.RO": (180, "ECB quarterly release about 6 months after the quarter"),
}


def _period_end(latest: dt.date, frequency: str) -> dt.date:
    """The last day of the period of a stored date. A daily or weekly value has the last day of its period (the
    tables store a week at its last day). A monthly, quarterly or annual value has the first day of its period."""
    if frequency == "annual":
        return dt.date(latest.year, 12, 31)
    if frequency in ("monthly", "quarterly"):
        month = latest.month if frequency == "monthly" else (latest.month + 2) // 3 * 3
        return dt.date(latest.year, month, calendar.monthrange(latest.year, month)[1])
    return latest


def _after_business_days(day: dt.date, n: int) -> dt.date:
    """The n-th day from Monday to Friday after day. Holidays count."""
    while n:
        day += dt.timedelta(days=1)
        n -= day.weekday() < _SATURDAY
    return day


def _next_period_end(latest: dt.date, frequency: str) -> dt.date:
    """The last day of the period after the period of a stored date: a daily value's next day from Monday to Friday,
    a weekly value's date plus 7 days (the tables store a week at its last day), and the last day of the next month,
    quarter or year (_period_end)."""
    if frequency == "daily":
        return _after_business_days(latest, 1)
    if frequency == "weekly":
        return latest + dt.timedelta(days=7)
    return _period_end(_add_months(latest, _MONTHS[frequency]), frequency)


def _deadline(latest: dt.date | None, frequency: str | None, series_id: str | None = None) -> dt.date | None:
    """The last day on which a series is not stale: the end of the period after its latest period with a value
    (_next_period_end), plus the release lag of the frequency: daily 10 business days (Monday to Friday), weekly 45
    days, monthly 90 days, quarterly 120 days, annual 18 months. A series_id in _RELEASE_LAG has its own lag (in
    business days for a daily series, else in days).
    None when the series has no value or another frequency."""
    if latest is None or (frequency != "daily" and frequency not in _MARGIN):
        return None
    end = _next_period_end(latest, frequency)
    lag = _RELEASE_LAG[series_id][0] if series_id in _RELEASE_LAG else None
    if frequency == "daily":
        # The day before the next business day after the lag: a weekend after the last business day is not stale.
        return _after_business_days(end, (lag or _DAILY_BUSINESS_DAYS) + 1) - dt.timedelta(days=1)
    if lag is not None:
        return end + dt.timedelta(days=lag)
    months, days = _MARGIN[frequency]
    return _add_months(end, months) + dt.timedelta(days=days)


def _overdue(latest: dt.date | None, frequency: str | None, today: dt.date,
             series_id: str | None = None) -> bool | None:
    """The stale rule of the indicator modules: True when today is after the deadline of the series (_deadline).
    None when the series has no value or another frequency."""
    deadline = _deadline(latest, frequency, series_id)
    return None if deadline is None else today > deadline


class StaleSeries(IndicatorSeries):
    """One stored indicators.* series, with whether its latest value is old (_overdue)."""

    stale: bool | None


async def _stale_series(sql: str) -> list[StaleSeries]:
    """The series list of the constant sql, each with its stale flag on today in US/Eastern (_overdue)."""
    today = today_et()
    return [StaleSeries(**s.model_dump(), stale=_overdue(s.latest_date, s.frequency, today, s.series_id))
            for s in await _indicator_series(sql)]


def _business_days(after: dt.date, to: dt.date) -> int:
    """The number of days from Monday to Friday after after, up to and including to. Holidays count."""
    weeks, rest = divmod((to - after).days, 7)
    # Each 7 days in a row hold 5 days from Monday to Friday.
    return weeks * 5 + sum((after + dt.timedelta(days=i)).weekday() < _SATURDAY for i in range(1, rest + 1))


def _hidden(series_id: str, last_date: dt.date | None, why: str) -> list:
    """No rows, and one UserWarning that names the series, why ("stale" or "ended") and its last date with a value.
    The value function of a module gives this for a series that it does not serve. The table keeps the rows."""
    # No registry, so it is not deduplicated: warnings.warn shows a warning once per calling line.
    warnings.warn_explicit(f"{series_id}: {why}: last value {last_date}; not served", UserWarning, __file__, 0)
    return []


async def _indicator(table: str, list_series, hint: str, series: str, start: date, end: date | None) -> list[IndicatorValue]:
    """One indicators.* series' values, read in its own dataset, gaps left out. list_series() is that table's list,
    with a stale flag on each series (_stale_series). A stale series gives no rows and one warning (_hidden)."""
    end = end or today_et()
    _check_range(start, end)
    picked = _resolve(series, await list_series(), hint)
    if picked.stale:
        return _hidden(picked.series_id, picked.latest_date, "stale")
    values = await _read_values(table, picked.series_id, start, end, picked.dataset)
    return [IndicatorValue(series_id=picked.series_id, name=picked.name, date=v.date, value=v.value, units=picked.units)
            for v in values if v.value is not None]
