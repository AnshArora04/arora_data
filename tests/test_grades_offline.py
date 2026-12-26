"""analyst_grades(), grades_consensus() and grades_historical(): the ticker check, the read of each table and the
synthetic data of the notebooks, with the database faked."""
import asyncio
import re
from datetime import date
from pathlib import Path

import pytest

from arora_data import _db, grades

# The ticker and the firms are prod labels. The rows are made up.
LIMITS = "WHERE ticker = ANY($1) AND date >= $2 AND date <= $3 ORDER BY ticker, date"
FUNCTIONS = [
    (grades.analyst_grades, grades._GRADES_SQL, grades.AnalystGrade, "analyst_grades", f"{LIMITS}, grading_company"),
    (grades.grades_consensus, grades._CONSENSUS_SQL, grades.GradesConsensus, "grades_consensus", LIMITS),
    (grades.grades_historical, grades._HISTORICAL_SQL, grades.GradeCounts, "grades_historical", LIMITS)]
IDS = [f.__name__ for f, *_ in FUNCTIONS]
SYNTHETIC = Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "estimates"
DAYS = {"AAPL": (date(2026, 11, 1), date(2026, 12, 1)), "MSFT": (date(2026, 12, 1),)}
ALL = (date.min, date.max)
each_function = pytest.mark.parametrize(("fn", "sql", "model", "table", "tail"), FUNCTIONS, ids=IDS)


def known(table):
    return grades._KNOWN_SQL.format(table=table)


@pytest.fixture
def db(monkeypatch):
    """A table with the rows of DAYS. The reads apply the ticker list and the 2 limits that the function sends."""
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if sql in {known(table) for *_, table, _ in FUNCTIONS}:
            return [{"ticker": t} for t in args[0] if t in DAYS]
        model = next(m for _, s, m, *_ in FUNCTIONS if s == sql)
        keys, start, end = args
        rows = []
        for ticker, day in [(t, d) for t in sorted(DAYS) for d in DAYS[t] if t in keys and start <= d <= end]:
            row = dict.fromkeys(model.model_fields) | {"ticker": ticker, "date": day}
            rows.append(row | ({"grading_company": "Made-Up Securities"} if "grading_company" in row else {"buy": 7}))
        return rows

    monkeypatch.setattr(grades, "_read", read)
    return reads


def days(found):
    return [(r.ticker, r.date) for r in found]


@each_function
def test_a_ticker_gives_all_its_rows_in_the_order_of_the_read(db, fn, sql, model, table, tail):
    found = asyncio.run(fn(" aapl "))
    assert [type(r) for r in found] == [model, model]
    assert days(found) == [("AAPL", date(2026, 11, 1)), ("AAPL", date(2026, 12, 1))]
    assert db == [(sql, ["AAPL"], *ALL)]


@each_function
def test_a_list_and_two_limits_are_one_read(db, fn, sql, model, table, tail):
    assert days(asyncio.run(fn(["msft", "aapl"]))) == [
        ("AAPL", date(2026, 11, 1)), ("AAPL", date(2026, 12, 1)), ("MSFT", date(2026, 12, 1))]
    assert days(asyncio.run(fn(["aapl", "msft"], date(2026, 11, 2)))) == [
        ("AAPL", date(2026, 12, 1)), ("MSFT", date(2026, 12, 1))]
    assert days(asyncio.run(fn("AAPL", end=date(2026, 11, 30)))) == [("AAPL", date(2026, 11, 1))]
    one_day = date(2026, 11, 1)  # start = end is one day; MSFT is stored with no row that day: no error, no warning
    assert days(asyncio.run(fn(["AAPL", "MSFT"], one_day, one_day))) == [("AAPL", one_day)]
    assert db == [(sql, ["MSFT", "AAPL"], *ALL), (sql, ["AAPL", "MSFT"], date(2026, 11, 2), date.max),
                  (sql, ["AAPL"], date.min, date(2026, 11, 30)), (sql, ["AAPL", "MSFT"], one_day, one_day),
                  (known(table), ["MSFT"])]


@each_function
def test_a_stored_ticker_with_no_row_in_the_dates_gives_an_empty_list(db, fn, sql, model, table, tail):
    assert asyncio.run(fn("AAPL", date(2020, 1, 1), date(2020, 12, 31))) == []
    assert asyncio.run(fn([])) == []


@each_function
def test_a_list_with_unknown_tickers_gives_the_others_and_one_warning_that_names_each(db, fn, sql, model, table, tail):
    with pytest.warns(UserWarning) as caught:
        found = asyncio.run(fn(["zzzz", "AAPL", "MSFT", 5, "zzzz"], end=date(2026, 11, 30)))
    assert days(found) == [("AAPL", date(2026, 11, 1))]
    assert [str(w.message) for w in caught] == [f"estimates.{table} has no ticker 'zzzz', 5: no rows for them"]
    with pytest.warns(UserWarning, match=f"^estimates.{table} has no ticker 'ZZZZ': no rows for it$"):
        asyncio.run(fn(["AAPL", "ZZZZ"]))


@each_function
@pytest.mark.parametrize("ticker", ["GOOG", "brk.a", "", " ", 5, ["ZZZA", "ZZZB"]])
def test_no_stored_ticker_raises_and_names_each(db, fn, sql, model, table, tail, ticker):
    names = ", ".join(map(repr, ticker if isinstance(ticker, list) else [ticker]))
    with pytest.raises(ValueError, match=f"^{re.escape(f'estimates.{table} has no ticker {names}')}$"):
        asyncio.run(fn(ticker))


@each_function
def test_bad_input_raises_before_the_read(db, fn, sql, model, table, tail):
    with pytest.raises(ValueError, match="start must be on or before end"):
        asyncio.run(fn("AAPL", date(2026, 2, 1), date(2026, 1, 1)))
    with pytest.raises(TypeError, match="ticker must be a str or a list, not tuple"):
        asyncio.run(fn(("AAPL", "MSFT")))
    assert db == []


def test_the_warning_points_at_the_caller(db):
    async def caller():
        return await grades.analyst_grades(["AAPL", "ZZZZ"])

    with pytest.warns(UserWarning) as caught:
        asyncio.run(caller())
    assert caught[0].filename == __file__


@each_function
def test_each_read_selects_the_model_fields_from_its_table_oldest_first(fn, sql, model, table, tail):
    assert sql == f"SELECT {', '.join(model.model_fields)} FROM estimates.{table} {tail}"  # noqa: S608 - the expected text
    assert f"FROM estimates.{table} WHERE ticker = k.ticker LIMIT 1" in known(table)


def test_the_synthetic_data_replaces_the_read_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    for obj, attr in [(_db, "_pool"), (grades, "_read")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(SYNTHETIC))
    import _synthetic_grades as synthetic  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    synthetic.use()
    changes = asyncio.run(grades.analyst_grades("aapl"))
    daily = asyncio.run(grades.grades_consensus("AAPL"))
    monthly = asyncio.run(grades.grades_historical("AAPL"))
    assert [(r.date, r.grading_company) for r in changes] == sorted((r.date, r.grading_company) for r in changes)
    assert {r.action for r in changes} <= {"maintain", "upgrade", "downgrade"} and len(changes) == 60
    assert [r.date for r in daily] == synthetic.DAYS and {r.consensus for r in daily} <= {"Buy", "Hold", "Sell"}
    assert [r.date for r in monthly] == synthetic.MONTHS and all(r.date.day == 1 for r in monthly)
    assert asyncio.run(grades.analyst_grades("AAPL")) == changes  # the same on every call
    assert asyncio.run(grades.analyst_grades("MSFT")) != changes
    both = asyncio.run(grades.analyst_grades(["MSFT", "AAPL"], changes[10].date, changes[20].date))
    assert [r for r in both if r.ticker == "AAPL"] == changes[10:21] and {r.ticker for r in both} == {"AAPL", "MSFT"}
    assert asyncio.run(grades.analyst_grades("AAPL", date(2000, 1, 1), date(2000, 1, 2))) == []
    with pytest.raises(ValueError, match="^estimates.grades_historical has no ticker 'ZZZZ'$"):
        asyncio.run(grades.grades_historical("ZZZZ"))
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(_db._pool())
