"""earnings_calendar(), dividends_calendar(), splits_calendar() and ipos_calendar(): the SQL and its arguments, the
symbol filter, the default end and the row mapping, with the database faked. Also the synthetic data and the 4
notebooks."""
import asyncio
import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import calendars

START, END = date(2026, 12, 1), date(2027, 3, 31)
# Made-up rows in the shape of the tables, each with a None value.
EARNINGS = [{"symbol": "ABCD", "date": START, "eps_actual": None, "eps_estimated": Decimal("1.250000"),
             "revenue_actual": None, "revenue_estimated": Decimal("1200000.00"), "last_updated": START}]
DIVIDENDS = [{"symbol": "1234.T", "ex_date": START, "record_date": START, "payment_date": END, "declaration_date": None,
              "dividend": Decimal("0.500000"), "adj_dividend": Decimal("0.250000"), "yield_pct": Decimal("2.500000"),
              "frequency": "Quarterly"}]
SPLITS = [{"symbol": "EFGH-B", "date": END, "numerator": Decimal("1.000000"), "denominator": Decimal("10.000000"),
           "split_type": None}]
IPOS = [{"symbol": "QRST", "date": START, "company": "Qrst Example Corp", "exchange": "NYSE", "actions": "Expected",
         "shares": 5_000_000, "price_range": "10.00 - 12.00", "market_cap": None}]
# (function, SQL, table, date column, rows)
CASES = [(calendars.earnings_calendar, calendars._EARNINGS_SQL, "earnings_calendar", "date", EARNINGS),
         (calendars.dividends_calendar, calendars._DIVIDENDS_SQL, "dividends_calendar", "ex_date", DIVIDENDS),
         (calendars.splits_calendar, calendars._SPLITS_SQL, "splits_calendar", "date", SPLITS),
         (calendars.ipos_calendar, calendars._IPOS_SQL, "ipos_calendar", "date", IPOS)]
MODELS = {calendars._EARNINGS_SQL: calendars.EarningsCalendarEvent,
          calendars._DIVIDENDS_SQL: calendars.DividendCalendarEvent,
          calendars._SPLITS_SQL: calendars.SplitCalendarEvent, calendars._IPOS_SQL: calendars.IpoCalendarEvent}
NAMES = [c[0].__name__ for c in CASES]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        return next(rows for _, s, _, _, rows in CASES if s == sql)

    monkeypatch.setattr(calendars, "_read", read)
    return reads


@pytest.mark.parametrize(("fn", "sql", "table", "column", "rows"), CASES, ids=NAMES)
def test_each_function_gives_the_stored_rows_of_its_table(db, fn, sql, table, column, rows):
    got = asyncio.run(fn(START, END))
    assert [type(r) for r in got] == [MODELS[sql]]
    assert [r.model_dump() for r in got] == rows
    assert db == [(sql, START, END, None)]


@pytest.mark.parametrize(("fn", "sql", "table", "column", "rows"), CASES, ids=NAMES)
def test_sql_reads_the_model_columns_of_one_table_in_the_range_by_date_then_symbol(fn, sql, table, column, rows):
    columns = ", ".join(MODELS[sql].model_fields)
    assert sql.startswith(f"\nSELECT {columns}\n  FROM events.{table}\n")
    assert f" WHERE {column} >= $1 AND {column} <= $2 AND ($3::text IS NULL OR symbol = $3)\n" in sql
    assert sql.endswith(f" ORDER BY {column}, symbol\n")
    assert list(MODELS[sql].model_fields) == list(rows[0]) and "source" not in sql and "ingested_at" not in sql


@pytest.mark.parametrize(("given", "sent"), [(" 1234.t ", "1234.T"), ("brk-b", "BRK-B"), ("Abcd.TO", "ABCD.TO")])
@pytest.mark.parametrize("fn", [c[0] for c in CASES], ids=NAMES)
def test_symbol_changes_only_case_and_end_spaces_and_keeps_a_dot(db, fn, given, sent):
    asyncio.run(fn(START, END, given))
    assert db[0][1:] == (START, END, sent)


@pytest.mark.parametrize("fn", [c[0] for c in CASES], ids=NAMES)
def test_default_end_is_today_in_eastern_time(db, monkeypatch, fn):
    monkeypatch.setattr(calendars, "today_et", lambda: date(2026, 12, 20))
    asyncio.run(fn(START))
    assert db[0][1:] == (START, date(2026, 12, 20), None)


@pytest.mark.parametrize("fn", [c[0] for c in CASES], ids=NAMES)
def test_a_future_start_with_no_end_asks_for_an_end_before_any_read(db, monkeypatch, fn):
    monkeypatch.setattr(calendars, "today_et", lambda: START)
    with pytest.raises(ValueError, match=f"^start {END} is after today .{START}., the default end: give an end"):
        asyncio.run(fn(END))
    assert db == []
    asyncio.run(fn(START))  # a start of today needs no end
    assert db[0][1:] == (START, START, None)


@pytest.mark.parametrize("fn", [c[0] for c in CASES], ids=NAMES)
def test_start_after_end_raises_before_any_read(db, fn):
    with pytest.raises(ValueError, match="start must be on or before end"):
        asyncio.run(fn(END, START))
    assert db == []


@pytest.mark.parametrize("fn", [c[0] for c in CASES], ids=NAMES)
def test_docstring_names_fmp_so_the_shared_notebook_check_finds_the_function(fn):
    assert "Source: FMP" in (fn.__doc__ or "")


FOLDER = Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "events"


@pytest.mark.parametrize("name", NAMES)
def test_the_notebook_is_saved_from_one_synthetic_run_from_the_top(name):
    notebook = json.loads((FOLDER / f"function_{name}.ipynb").read_text())
    cells = [c for c in notebook["cells"] if c["cell_type"] == "code"]
    assert "".join(cells[0]["source"]).startswith("import _synthetic_calendars as _synthetic\n\n_synthetic.use()")
    printed = "".join("".join(o.get("text", "")) for o in cells[0]["outputs"] if o.get("name") == "stdout")
    assert printed == "Data: synthetic\n", "saved after a real-data run: re-run without ARORA_REAL_DATA=1"
    assert [c["execution_count"] for c in cells] == list(range(1, len(cells) + 1)), "not one run from the top"
    errors = [o for c in cells for o in c["outputs"] if o.get("output_type") == "error"]
    assert errors == []
    assert re.search(rf"(?<![\w.]){name}\(", "".join("".join(c["source"]) for c in cells[1:]))


def test_synthetic_mode_gives_made_up_rows_and_blocks_any_other_read(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    from arora_data import _db, fred
    for obj, attr in [(_db, "_pool"), (calendars, "_read")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(FOLDER))
    import _synthetic_calendars  # pyright: ignore[reportMissingImports] (the notebook folder is on sys.path)

    _synthetic_calendars.use()
    year = (date(2026, 1, 1), date(2027, 6, 30))
    earnings = asyncio.run(calendars.earnings_calendar(*year))
    assert [(r.date, r.symbol) for r in earnings] == sorted((r.date, r.symbol) for r in earnings)
    assert {r.symbol for r in earnings} == {s for s, _, _ in _synthetic_calendars.SYMBOLS}
    assert all((r.eps_actual is None) == (r.date > _synthetic_calendars.READ) for r in earnings)
    tokyo = asyncio.run(calendars.dividends_calendar(*year, " 1234.t"))
    assert tokyo and {r.symbol for r in tokyo} == {"1234.T"}
    assert [r.symbol for r in asyncio.run(calendars.splits_calendar(*year))] == ["IJKL-B", "MNOP.L"]
    assert [r.date for r in asyncio.run(calendars.ipos_calendar(date(2026, 11, 19), date(2026, 11, 19)))] == [
        date(2026, 11, 19)]
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(fred.fred("DFF", date(2026, 1, 1)))  # a read it does not replace must not reach prod
