"""analyst_grades(), grades_consensus() and grades_historical(): the ticker check, the read of each table and the
synthetic data of the notebooks, with the database faked."""
import asyncio
import re
from datetime import date
from pathlib import Path

import pytest

from arora_data import _db, grades

# The ticker and the firms are prod labels. The rows are made up.
FUNCTIONS = [
    (grades.analyst_grades, grades._GRADES_SQL, grades.AnalystGrade, "analyst grades",
     "analyst_grades WHERE ticker = $1 ORDER BY date, grading_company"),
    (grades.grades_consensus, grades._CONSENSUS_SQL, grades.GradesConsensus, "grades consensus",
     "grades_consensus WHERE ticker = $1 ORDER BY date"),
    (grades.grades_historical, grades._HISTORICAL_SQL, grades.GradeCounts, "historical grades",
     "grades_historical WHERE ticker = $1 ORDER BY date")]
IDS = [f.__name__ for f, *_ in FUNCTIONS]
SYNTHETIC = Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "estimates"


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        model = next(m for _, s, m, *_ in FUNCTIONS if s == sql)
        if args[0] != "AAPL":
            return []
        rows = [dict.fromkeys(model.model_fields) for _ in range(2)]
        for row, on in zip(rows, (date(2026, 11, 1), date(2026, 12, 1)), strict=True):
            row.update(ticker="AAPL", date=on)
            row.update({"grading_company": "Made-Up Securities"} if "grading_company" in row else {"buy": 7})
        return rows

    monkeypatch.setattr(grades, "_read", read)
    return reads


@pytest.mark.parametrize(("fn", "sql", "model", "kind", "tail"), FUNCTIONS, ids=IDS)
def test_a_ticker_gives_its_rows_in_the_order_of_the_read(db, fn, sql, model, kind, tail):
    found = asyncio.run(fn(" aapl "))
    assert [type(r) for r in found] == [model, model]
    assert [(r.ticker, r.date) for r in found] == [("AAPL", date(2026, 11, 1)), ("AAPL", date(2026, 12, 1))]
    assert db == [(sql, "AAPL")]


@pytest.mark.parametrize(("fn", "sql", "model", "kind", "tail"), FUNCTIONS, ids=IDS)
@pytest.mark.parametrize(("ticker", "key"), [("MSFT", "MSFT"), ("brk.a", "BRK-A"), ("", None), (" ", None), (5, None)])
def test_a_ticker_with_no_rows_raises(db, fn, sql, model, kind, tail, ticker, key):
    with pytest.raises(ValueError, match=f"^{re.escape(repr(ticker))} has no stored {kind}$"):
        asyncio.run(fn(ticker))
    assert db == ([(sql, key)] if key else [])


@pytest.mark.parametrize(("fn", "sql", "model", "kind", "tail"), FUNCTIONS, ids=IDS)
def test_each_read_selects_the_model_fields_from_its_table_oldest_first(fn, sql, model, kind, tail):
    assert sql == f"SELECT {', '.join(model.model_fields)} FROM estimates.{tail}"  # noqa: S608 - the expected text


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
    with pytest.raises(ValueError, match="^'ZZZZ' has no stored historical grades$"):
        asyncio.run(grades.grades_historical("ZZZZ"))
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(_db._pool())
