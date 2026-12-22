"""Read-only checks of the 4 calendar functions against prod. Skipped when there is no .env.

Each read goes by an index: the primary key (symbol, date) or the index (date DESC). The symbols and dates come from
prod at run time, thus no FMP value is in this file."""
from datetime import timedelta

import pytest

from arora_data import _db, calendars, sync

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


# (function, table, date column, model)
CASES = [(calendars.earnings_calendar, "events.earnings_calendar", "date", calendars.EarningsCalendarEvent),
         (calendars.dividends_calendar, "events.dividends_calendar", "ex_date", calendars.DividendCalendarEvent),
         (calendars.splits_calendar, "events.splits_calendar", "date", calendars.SplitCalendarEvent),
         (calendars.ipos_calendar, "events.ipos_calendar", "date", calendars.IpoCalendarEvent)]
IDS = [c[0].__name__ for c in CASES]


def latest(table, column, where="TRUE"):
    """The symbol and the date of the newest row (future dates too), by the index (date DESC)."""
    # table, column and where are constants of this file.
    sql = f"SELECT symbol, {column} AS day FROM {table} WHERE {where} ORDER BY {column} DESC LIMIT 1"  # noqa: S608
    return query(sql)[0]


def direct(model, table, column, start, end, symbol=None):
    """The rows that the function must give, by the direct SQL."""
    where = f"{column} >= $1 AND {column} <= $2" + ("" if symbol is None else " AND symbol = $3")
    sql = f"SELECT {', '.join(model.model_fields)} FROM {table} WHERE {where} ORDER BY {column}, symbol"  # noqa: S608
    return [dict(r) for r in query(sql, start, end, *([] if symbol is None else [symbol]))]


@pytest.mark.parametrize(("fn", "table", "column", "model"), CASES, ids=IDS)
def test_one_symbol_on_a_short_range_is_the_direct_sql(fn, table, column, model):
    row = latest(table, column)
    day, symbol = row["day"], row["symbol"]
    served = sync._sync(fn)(day - timedelta(days=60), day, f" {symbol.lower()} ")
    assert [r.model_dump() for r in served] == direct(model, table, column, day - timedelta(days=60), day, symbol)
    assert (served[-1].symbol, getattr(served[-1], column)) == (symbol, day)  # the end date is in the range
    assert [getattr(r, column) for r in sync._sync(fn)(day, day + timedelta(days=5), symbol)][0] == day  # the start too


@pytest.mark.parametrize(("fn", "table", "column", "model"), CASES, ids=IDS)
def test_all_symbols_on_a_short_range_is_the_direct_sql_by_date_then_symbol(fn, table, column, model):
    day = latest(table, column)["day"]
    sparse = table in ("events.splits_calendar", "events.ipos_calendar")  # few rows near the newest date
    start = day - timedelta(days=45 if sparse else 3)
    served = [r.model_dump() for r in sync._sync(fn)(start, day)]
    assert served == direct(model, table, column, start, day)
    assert len({r["symbol"] for r in served}) > 1


def test_a_symbol_with_an_exchange_suffix_keeps_its_dot():
    row = latest("events.earnings_calendar", "date", "date <= current_date AND symbol LIKE '%.%'")
    served = sync._sync(calendars.earnings_calendar)(row["day"], row["day"], row["symbol"].lower())
    assert [(r.symbol, r.date) for r in served] == [(row["symbol"], row["day"])]
