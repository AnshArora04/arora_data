"""industry_pe_history() and industry_performance_history(): the SQL and its arguments, the industry and exchange
names, the default end, the row mapping, the synthetic data and the notebooks, with the database faked."""
import asyncio
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import industry_history as ih

START, END = date(2026, 1, 5), date(2026, 1, 6)
MARKET = Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "market"
# Made-up rows in the shape of the tables.
PE = [{"industry": "Semiconductors", "exchange": "AMEX", "date": START, "pe": None},
      {"industry": "Semiconductors", "exchange": "NASDAQ", "date": START, "pe": Decimal("30.1234")}]
PERFORMANCE = [{"industry": "Semiconductors", "exchange": "NYSE", "date": START,
                "average_change": Decimal("-1.234567")}]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        return {ih._PE_SQL: PE, ih._PERFORMANCE_SQL: PERFORMANCE}[sql]

    monkeypatch.setattr(ih, "_read", read)
    return reads


def test_industry_pe_history_gives_the_stored_rows(db):
    got = asyncio.run(ih.industry_pe_history("Semiconductors", START, END))
    assert [r.model_dump() for r in got] == PE
    assert db == [(ih._PE_SQL, "Semiconductors", START, END, None)]


def test_industry_performance_history_gives_the_stored_rows(db):
    got = asyncio.run(ih.industry_performance_history("Semiconductors", START, END, "nyse"))
    assert [r.model_dump() for r in got] == PERFORMANCE
    assert db == [(ih._PERFORMANCE_SQL, "Semiconductors", START, END, "NYSE")]


def test_industry_and_exchange_names_in_any_case_and_spacing(db):
    asyncio.run(ih.industry_pe_history("  software -   APPLICATION ", START, END, " Nasdaq "))
    asyncio.run(ih.industry_performance_history("reit - office", START, END))
    assert db == [(ih._PE_SQL, "Software - Application", START, END, "NASDAQ"),
                  (ih._PERFORMANCE_SQL, "REIT - Office", START, END, None)]


def test_default_end_is_today_in_eastern_time(db, monkeypatch):
    monkeypatch.setattr(ih, "today_et", lambda: date(2026, 2, 1))
    asyncio.run(ih.industry_performance_history("Biotechnology", START))
    assert db == [(ih._PERFORMANCE_SQL, "Biotechnology", START, date(2026, 2, 1), None)]


def test_sql_reads_one_industry_in_the_range_by_date_then_exchange():
    assert "SELECT industry, exchange, date, pe\n  FROM market.industry_pe_history\n" in ih._PE_SQL
    assert "average_change\n  FROM market.industry_performance_history\n" in ih._PERFORMANCE_SQL
    for sql in (ih._PE_SQL, ih._PERFORMANCE_SQL):
        assert "WHERE industry = $1 AND date >= $2 AND date <= $3 AND ($4::text IS NULL OR exchange = $4)" in sql
        assert sql.rstrip().endswith("ORDER BY date, exchange")


def test_the_functions_name_fmp_as_the_source():
    # test_notebooks_offline.py finds the FMP functions, whose notebooks must be synthetic, by this text.
    assert all("Source: FMP" in (f.__doc__ or "") for f in (ih.industry_pe_history, ih.industry_performance_history))


def test_the_industries_are_the_145_names_of_the_tables():
    # The prod test compares the names with the tables; this checks the constant itself.
    assert len(ih.INDUSTRIES) == len(set(ih.INDUSTRIES)) == len(ih._NAMES) == 145
    assert {"Biotechnology", "REIT - Office", "Airlines, Airports & Air Services"} <= set(ih.INDUSTRIES)
    assert all(n == " ".join(n.split()) for n in ih.INDUSTRIES)


@pytest.mark.parametrize("name", ["Semis", "", None, "Software-Application", "Technology"])
def test_another_industry_raises_before_any_read(db, name):
    with pytest.raises(ValueError, match=r"is not an industry: use a name of INDUSTRIES \(145 names\)$"):
        asyncio.run(ih.industry_pe_history(name, START, END))
    assert db == []


@pytest.mark.parametrize("name", ["LSE", "", "ALL"])
def test_another_exchange_raises_before_any_read(db, name):
    with pytest.raises(ValueError, match=r"is not an exchange: use one of AMEX, NASDAQ, NYSE, or None for all$"):
        asyncio.run(ih.industry_performance_history("Biotechnology", START, END, name))
    assert db == []


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        asyncio.run(ih.industry_pe_history("Biotechnology", END, START))
    assert db == []


def test_synthetic_data_replaces_the_industry_reads_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    from arora_data import _db, fred
    for obj, attr in [(_db, "_pool"), (ih, "_read")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(MARKET))
    import _synthetic_industry_history  # pyright: ignore[reportMissingImports] (the notebook folder is on sys.path)

    _synthetic_industry_history.use()
    pe = asyncio.run(ih.industry_pe_history("semiconductors", date(2026, 1, 1), date(2026, 1, 9)))
    exchanges = sorted({r.exchange for r in pe})
    assert {"NASDAQ", "NYSE"} <= set(exchanges) and all(r.industry == "Semiconductors" for r in pe)
    assert [(r.date, r.exchange) for r in pe] == [(d, e) for d in sorted({r.date for r in pe}) for e in exchanges]
    assert len(pe) == 7 * len(exchanges)  # 7 weekdays
    assert {r.exchange for r in asyncio.run(ih.industry_pe_history("Biotechnology", START, END, "NYSE"))} == {"NYSE"}
    amex = [asyncio.run(ih.industry_pe_history(n, START, END, "AMEX")) for n in ih.INDUSTRIES[:20]]
    assert 0 < sum(rows == [] for rows in amex) < 20, "some industries, not all, must have no AMEX rows"
    change = asyncio.run(ih.industry_performance_history("Biotechnology", START, END, "NASDAQ"))
    assert len(change) == 2 and all(-50 <= (r.average_change or 0) <= 50 for r in change)
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(fred.fred("DFF", date(2026, 1, 1)))  # a read it does not replace must not reach prod


@pytest.mark.parametrize("name", ["function_industry_pe_history.ipynb", "function_industry_performance_history.ipynb"])
def test_the_notebook_is_saved_from_one_synthetic_run_from_the_top(name):
    cells = [c for c in json.loads((MARKET / name).read_text())["cells"] if c["cell_type"] == "code"]
    assert "_synthetic.use()" in "".join(cells[0]["source"]), "the first code cell must switch to synthetic data"
    printed = "".join("".join(o.get("text", "")) for o in cells[0]["outputs"] if o.get("name") == "stdout")
    assert printed == "Data: synthetic\n", "saved after a real-data run: re-run without ARORA_REAL_DATA=1"
    counts = [c["execution_count"] for c in cells]
    assert counts == list(range(1, len(cells) + 1)), "not one run from the top: re-run all"
    assert not any(o.get("output_type") == "error" for c in cells for o in c["outputs"])
