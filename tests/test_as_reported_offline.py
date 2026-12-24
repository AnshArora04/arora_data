"""usa_statements_as_reported(): the statement, period and ticker checks, the table of each pair, the JSON of data and the
synthetic data of the notebook, with the database faked."""
import asyncio
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, as_reported

# The tickers and the XBRL keys are prod labels. The values are made up.
SYNTHETIC = Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "fundamentals"
DATA = '{"netincomeloss": 12345000000, "earningspersharediluted": 1.2300000000000002, "auditorname": "X LLP", "x": null}'


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if args[0] != "BRK-B":
            return []
        quarter = None if "NULL::text AS fiscal_quarter" in sql else "Q1"
        return [{"ticker": "BRK-B", "fiscal_year": year, "fiscal_quarter": quarter, "period_end_date": date(year, 3, 31),
                 "reported_currency": "USD", "data": DATA} for year in (2024, 2025)]

    monkeypatch.setattr(as_reported, "_read", read)
    return reads


def test_a_ticker_gives_its_rows_in_the_order_of_the_read_with_data_as_a_dict(db):
    found = asyncio.run(as_reported.usa_statements_as_reported(" brk-b ", "full", "quarterly"))
    assert [(r.ticker, r.fiscal_year, r.fiscal_quarter) for r in found] == [("BRK-B", 2024, "Q1"), ("BRK-B", 2025, "Q1")]
    assert found[0].data == {"netincomeloss": 12345000000, "earningspersharediluted": Decimal("1.2300000000000002"),
                             "auditorname": "X LLP", "x": None}
    assert type(found[0].data["netincomeloss"]) is int  # a whole number stays exact, a fraction is never a float
    assert db == [(as_reported._SQL["full", "quarterly"], "BRK-B")]


def test_the_default_is_the_annual_income_statement(db):
    found = asyncio.run(as_reported.usa_statements_as_reported("BRK-B"))
    assert {r.fiscal_quarter for r in found} == {None}
    assert db == [(as_reported._SQL["income", "annual"], "BRK-B")]


@pytest.mark.parametrize(("statement", "period", "sql"), [
    ("income", "annual", "SELECT ticker, fiscal_year, NULL::text AS fiscal_quarter, period_end_date, reported_currency,"
                         " data FROM fundamentals.income_statements_as_reported WHERE ticker = $1 ORDER BY fiscal_year"),
    ("balance", "quarterly", "SELECT ticker, fiscal_year, fiscal_quarter, period_end_date, reported_currency, data FROM"
                             " fundamentals.balance_sheets_as_reported_quarterly WHERE ticker = $1"
                             " ORDER BY fiscal_year, fiscal_quarter"),
    ("cash_flow", "annual", "SELECT ticker, fiscal_year, NULL::text AS fiscal_quarter, period_end_date,"
                            " reported_currency, data FROM fundamentals.cash_flow_statements_as_reported"
                            " WHERE ticker = $1 ORDER BY fiscal_year"),
    ("full", "quarterly", "SELECT ticker, fiscal_year, fiscal_quarter, period_end_date, reported_currency, data FROM"
                          " fundamentals.financial_statements_full_as_reported_quarterly WHERE ticker = $1"
                          " ORDER BY fiscal_year, fiscal_quarter")])
def test_each_statement_and_period_reads_its_own_table_oldest_first(db, statement, period, sql):
    asyncio.run(as_reported.usa_statements_as_reported("BRK-B", statement, period))
    assert db == [(sql, "BRK-B")]
    assert len(as_reported._SQL) == 8 and len(set(as_reported._SQL.values())) == 8


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"statement": "cashflow"}, "statement must be one of income, balance, cash_flow, full, not 'cashflow'"),
    ({"statement": None}, "statement must be one of income, balance, cash_flow, full, not None"),
    ({"period": "ttm"}, "period must be one of annual, quarterly, not 'ttm'"),
    ({"period": "Q1"}, "period must be one of annual, quarterly, not 'Q1'")])
def test_another_statement_or_period_raises_before_any_read(db, kwargs, message):
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        asyncio.run(as_reported.usa_statements_as_reported("BRK-B", **kwargs))
    assert db == []


@pytest.mark.parametrize(("ticker", "key"), [("MSFT", "MSFT"), ("brk.a", "BRK-A"), ("", None), (" ", None), (5, None)])
def test_a_ticker_with_no_rows_raises(db, ticker, key):
    with pytest.raises(ValueError, match=f"^{re.escape(repr(ticker))} has no stored quarterly balance statement as"
                                         " reported$"):
        asyncio.run(as_reported.usa_statements_as_reported(ticker, "balance", "quarterly"))
    assert db == ([(as_reported._SQL["balance", "quarterly"], key)] if key else [])


def test_the_synthetic_data_replaces_the_read_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    for obj, attr in [(_db, "_pool"), (as_reported, "_read")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(SYNTHETIC))
    import _synthetic_as_reported as synthetic  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    synthetic.use()
    annual = asyncio.run(as_reported.usa_statements_as_reported("aapl"))
    quarters = asyncio.run(as_reported.usa_statements_as_reported("AAPL", "balance", "quarterly"))
    assert [(r.fiscal_year, r.fiscal_quarter) for r in annual] == [(y, None) for y in range(2016, 2026)]
    assert [r.fiscal_quarter for r in quarters[:5]] == ["Q1", "Q2", "Q3", "Q4", "Q1"] and len(quarters) == 40
    assert {k for r in quarters for k in r.data} == set(synthetic.ITEMS["balance"])
    assert all(isinstance(v, int) and v > 0 for r in quarters for v in r.data.values())
    assert asyncio.run(as_reported.usa_statements_as_reported("AAPL")) == annual  # the same on every call
    assert asyncio.run(as_reported.usa_statements_as_reported("MSFT")) != annual
    with pytest.raises(ValueError, match="^'ZZZZ' has no stored annual full statement as reported$"):
        asyncio.run(as_reported.usa_statements_as_reported("ZZZZ", "full"))
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(_db._pool())


def test_the_rows_make_a_dataframe_with_data_as_an_object_column(db):
    pl = pytest.importorskip("polars")
    from arora_data.frames import to_df

    df = to_df(asyncio.run(as_reported.usa_statements_as_reported("BRK-B", "full")), as_reported.ReportedStatement)
    assert df.schema["data"] == pl.Object and df.shape == (2, 6)
    assert df["data"][0]["earningspersharediluted"] == Decimal("1.2300000000000002")
