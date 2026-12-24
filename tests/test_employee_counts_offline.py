"""employee_counts(): the ticker key, the unknown ticker and the SQL that it sends, with the database faked. The rows
are made up: FMP data is not published."""
import asyncio
import datetime as dt
from pathlib import Path

import pytest

from arora_data import _db, employee_counts, usa_industry

D = dt.date
FIELDS = ["ticker", "cik", "company_name", "period_of_report", "filing_date", "form_type", "employee_count",
          "filing_url"]
ROWS = [{"ticker": "ZZ-B", "cik": "0000000001", "company_name": "Made-Up Inc.", "period_of_report": D(y, 9, 30),
         "filing_date": D(y, 11, 2), "form_type": "10-K", "employee_count": 100 + y - 2024,
         "filing_url": "https://example.com"} for y in (2024, 2025)]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        assert sql == employee_counts._COUNTS_SQL
        return [dict(r) for r in ROWS if r["ticker"] == args[0]]

    monkeypatch.setattr(employee_counts, "_read", read)
    return reads


def test_one_ticker(db):
    got = asyncio.run(employee_counts.employee_counts(" zz.b "))
    assert [r.model_dump() for r in got] == ROWS
    assert db == [(employee_counts._COUNTS_SQL, "ZZ-B")]


def test_unknown_ticker_raises(db):
    with pytest.raises(ValueError, match=r"^'nope' is not a ticker of reference.employee_count_history$"):
        asyncio.run(employee_counts.employee_counts("nope"))
    assert db == [(employee_counts._COUNTS_SQL, "NOPE")]


@pytest.mark.parametrize("ticker", ["", "  ", None, 5])
def test_blank_ticker_raises_with_no_read(db, ticker):
    with pytest.raises(ValueError, match=r"is not a ticker of reference.employee_count_history$"):
        asyncio.run(employee_counts.employee_counts(ticker))
    assert db == []


def test_sql_reads_the_index_and_selects_each_field_of_the_row():
    select, rest = employee_counts._COUNTS_SQL.split("  FROM ")
    assert rest == "reference.employee_count_history\n WHERE ticker = $1\n ORDER BY period_of_report\n"
    assert [c.strip() for c in select.removeprefix("\nSELECT ").split(",")] == FIELDS
    assert list(employee_counts.EmployeeCount.model_fields) == FIELDS


def test_synthetic_mode_serves_made_up_rows_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(employee_counts, "_read", employee_counts._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "reference"))
    import _synthetic_employee_counts  # pyright: ignore[reportMissingImports] - on sys.path only at run time

    _synthetic_employee_counts.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(employee_counts.employee_counts("aapl"))
    assert got and all(r.ticker == "AAPL" for r in got)
    assert [r.period_of_report for r in got] == sorted(r.period_of_report for r in got)
    with pytest.raises(ValueError, match="is not a ticker"):
        asyncio.run(employee_counts.employee_counts("NOT-A-TICKER"))
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
