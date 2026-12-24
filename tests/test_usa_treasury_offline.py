"""usa_treasury() tenors, ALL and missing values, with the database faked."""
import asyncio
import contextlib
import warnings
from datetime import date
from decimal import Decimal

import pytest

from arora_data import _readers, usa_treasury as tr

D1, D2, D3 = date(2026, 11, 4), date(2026, 11, 5), date(2026, 11, 6)
COLUMNS = list(tr.TENORS.values())


def row(d, **values):
    return {"date": d, **{c: None for c in COLUMNS}, **{c: Decimal(v) for c, v in values.items()}}


# Made-up yields: the rows of macro.treasury_rates come from FMP, and FMP data can't be published.
ROWS = [
    row(D1, month3="1.10", year10="2.20", year30="3.30"),
    row(D2),  # a day with no values (2010-10-11 in prod)
    row(D3, month3="1.15", year10="2.25"),  # no 30Y that day
]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def rows(start, end):
        reads.append((start, end))
        return [r for r in ROWS if start <= r["date"] <= end]

    monkeypatch.setattr(tr, "_rows", rows)
    return reads


def run(tenor=None, start=D1, end=D3):
    return asyncio.run(tr.usa_treasury(start, end, tenor))


def test_one_tenor_by_date_leaving_out_days_with_no_value(db):
    assert [(r.tenor, r.date, r.yield_pct) for r in run("10Y")] == [
        ("10Y", D1, Decimal("2.20")), ("10Y", D3, Decimal("2.25"))]
    assert [r.date for r in run("30Y")] == [D1]
    assert run("1M") == []
    assert db == [(D1, D3)] * 3


def test_no_tenor_or_all_gives_every_tenor_in_maturity_order_then_date(db):
    rows = run()
    assert [(r.tenor, r.date) for r in rows] == [("3M", D1), ("3M", D3), ("10Y", D1), ("10Y", D3), ("30Y", D1)]
    assert run("all") == run(" ALL ") == rows


def test_a_tenor_in_any_case_or_by_column_name(db):
    assert run("10y") == run(" 10Y ") == run("year10") == run("YEAR10") == run("10 y")


def test_tenors_are_in_maturity_order_and_columns_are_unique():
    assert list(tr.TENORS) == ["1M", "2M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y"]
    assert len(set(COLUMNS)) == 12


@pytest.mark.parametrize("tenor", ["10", "4M", "10 years", "yield10", "", 10])
def test_bad_tenor_rejected_before_any_read(db, tenor):
    with pytest.raises(ValueError, match="is not a tenor: use one of 1M, 2M, 3M"):
        run(tenor)
    assert db == []


def test_start_after_end_rejected(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        run(start=D3, end=D1)
    assert db == []


@pytest.fixture
def table(monkeypatch):
    """The real _rows with the database faked: the newest stored day is D3 (a Friday), and the rows are ROWS."""
    reads = []

    @contextlib.asynccontextmanager
    async def connection():
        yield "conn"

    async def fetch(conn, sql, *args):
        reads.append(sql)
        if sql is tr._NEWEST_SQL:
            return [{"date": max((r["date"] for r in ROWS), default=None)}]
        assert sql is tr._SQL
        return [r for r in ROWS if args[0] <= r["date"] <= args[1]]

    monkeypatch.setattr(tr, "connection", connection)
    monkeypatch.setattr(tr, "fetch", fetch)
    return reads


def warned(today, monkeypatch, tenor: str | None = "10Y"):
    """The rows of one call on today and the text of each warning that it gave."""
    monkeypatch.setattr(tr, "today_et", lambda: today)
    with warnings.catch_warnings(record=True) as caught:
        rows = run(tenor)
    return rows, [str(w.message) for w in caught]


def test_the_table_is_served_up_to_10_business_days_after_its_newest_day(table, monkeypatch):
    # D3 is Friday 2026-11-06: Friday 2026-11-20 is 10 business days after it, and the weekend after it too.
    rows, caught = warned(date(2026, 11, 22), monkeypatch)
    assert [r.date for r in rows] == [D1, D3] and caught == []
    assert table == [tr._NEWEST_SQL, tr._SQL]


def test_a_stale_table_gives_no_rows_and_one_warning_without_a_row_read(table, monkeypatch):
    # Monday 2026-11-23 is 11 business days after D3.
    assert warned(date(2026, 11, 23), monkeypatch) == ([], ["usa_treasury: stale: last value 2026-11-06; not served"])
    assert warned(date(2026, 11, 23), monkeypatch, None) == ([], ["usa_treasury: stale: last value 2026-11-06; not served"])
    assert table == [tr._NEWEST_SQL] * 2


def test_an_empty_table_gives_no_rows_and_no_warning(table, monkeypatch):
    monkeypatch.setitem(globals(), "ROWS", [])
    assert warned(date(2026, 11, 23), monkeypatch) == ([], [])
    assert table == [tr._NEWEST_SQL, tr._SQL]


@pytest.mark.parametrize("after, to, count", [
    (date(2026, 11, 6), date(2026, 11, 6), 0),    # the same day
    (date(2026, 11, 6), date(2026, 11, 8), 0),    # Friday to Sunday
    (date(2026, 11, 6), date(2026, 11, 9), 1),    # Friday to Monday
    (date(2026, 11, 6), date(2026, 11, 20), 10),  # 2 weeks
    (date(2026, 11, 7), date(2026, 11, 23), 11),  # Saturday to Monday 2 weeks later
    (date(2026, 11, 4), date(2026, 11, 24), 14),  # Wednesday to Tuesday 3 weeks later: 2 + 5 + 5 + 2
])
def test_business_days_count_monday_to_friday_after_the_first_day_up_to_the_last(after, to, count):
    assert _readers._business_days(after, to) == count
