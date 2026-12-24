"""usa_executive_compensation(): the ticker key, the year, the row fields and the SQL, with the database faked. The rows are made up: FMP data is not published."""
import asyncio
import importlib
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, usa_industry, usa_executive_compensation


def selected(sql):
    """The output names of the SELECT list of sql."""
    select = sql.split("  FROM ")[0].removeprefix("\nSELECT ")
    return [c.split()[-1] for c in select.replace("\n", " ").split(",")]

ROW = {"ticker": "ZZTA", "cik": "0000000001", "company_name": "Made-Up Alpha", "year": 2025,
       "name_and_position": "A. Person :: Chief Executive Officer", "salary": Decimal("1000000.00"),
       "bonus": Decimal(0), "stock_award": Decimal("2000000.00"), "option_award": Decimal(0),
       "incentive_plan_compensation": None, "all_other_compensation": Decimal("100.00"), "total": Decimal("3000100.00"),
       "filing_date": dt.date(2026, 1, 8), "acceptance_time": dt.datetime(2026, 1, 8, 16, 31, 36),  # noqa: DTZ001
       "filing_url": "https://example.com/def14a", "as_of": dt.date(2026, 11, 25)}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        return [dict(ROW)]

    monkeypatch.setattr(usa_executive_compensation, "_read", read)
    return reads


def test_all_years(db):
    got = asyncio.run(usa_executive_compensation.usa_executive_compensation("ZZTA"))
    assert [r.model_dump() for r in got] == [ROW]
    assert db == [(usa_executive_compensation._TICKER_SQL, "ZZTA")]


def test_one_year_and_the_ticker_key(db):
    asyncio.run(usa_executive_compensation.usa_executive_compensation(" zz.b ", 2024))
    assert db == [(usa_executive_compensation._YEAR_SQL, "ZZ-B", 2024)]


@pytest.mark.parametrize("ticker", ["", "  ", None, 5])
def test_blank_ticker_raises_with_no_read(db, ticker):
    with pytest.raises(ValueError, match=r"^give a ticker"):
        asyncio.run(usa_executive_compensation.usa_executive_compensation(ticker))
    assert db == []


def test_sql_leads_with_the_ticker_and_selects_each_field_of_the_row():
    assert usa_executive_compensation._TICKER_SQL.endswith(
        "  FROM reference.executive_compensation\n WHERE ticker = $1\n ORDER BY year DESC, name_and_position\n")
    assert usa_executive_compensation._YEAR_SQL.endswith(
        "  FROM reference.executive_compensation\n WHERE ticker = $1 AND year = $2\n ORDER BY name_and_position\n")
    fields = list(usa_executive_compensation.ExecutiveCompensation.model_fields)
    assert selected(usa_executive_compensation._TICKER_SQL) == selected(usa_executive_compensation._YEAR_SQL) == fields
    assert "ingested_at::date AS as_of" in usa_executive_compensation._TICKER_SQL


def test_synthetic_mode_serves_made_up_rows_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(usa_executive_compensation, "_read", usa_executive_compensation._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "reference"))
    synthetic = importlib.import_module("_synthetic_usa_executive_compensation")  # the notebook folder is not a package

    synthetic.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(usa_executive_compensation.usa_executive_compensation("aapl", 2025))
    assert len(got) == 3 and {r.year for r in got} == {2025}  # 1 row for each executive and year
    assert [r.year for r in asyncio.run(usa_executive_compensation.usa_executive_compensation("AAPL"))][:1] == [2025]
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
