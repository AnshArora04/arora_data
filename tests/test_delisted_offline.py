"""delisted_companies(): the ticker key, the date filters, the checks of the arguments, the row fields and the SQL that
it sends, with the database faked. The rows are made up: FMP data is not published."""
import asyncio
import datetime as dt
import importlib
from pathlib import Path

import pytest

from arora_data import _db, delisted, usa_industry

D = dt.date
OLD = {"symbol": "ZZ-B", "company_name": None, "exchange": "NYSE", "ipo_date": D(2001, 1, 2), "delisted_date": D(2024, 3, 1)}
NEW = {"symbol": "ZZTA", "company_name": "Made-Up Alpha Inc.", "exchange": "NASDAQ", "ipo_date": D(2010, 5, 6),
       "delisted_date": D(2026, 12, 30)}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        assert sql == delisted._DELISTED_SQL
        symbol, start, end = args
        return [dict(r) for r in (OLD, NEW) if symbol in (None, r["symbol"])
                and (start is None or r["delisted_date"] >= start) and (end is None or r["delisted_date"] <= end)]

    monkeypatch.setattr(delisted, "_read", read)
    return reads


def test_all_rows(db):
    assert [r.model_dump() for r in asyncio.run(delisted.delisted_companies())] == [OLD, NEW]
    assert db == [(delisted._DELISTED_SQL, None, None, None)]


def test_ticker_key(db):
    assert [r.symbol for r in asyncio.run(delisted.delisted_companies(" zz.b "))] == ["ZZ-B"]
    assert db == [(delisted._DELISTED_SQL, "ZZ-B", None, None)]


def test_a_ticker_with_no_delisting_gives_an_empty_list(db):
    assert asyncio.run(delisted.delisted_companies("aapl")) == []
    assert db == [(delisted._DELISTED_SQL, "AAPL", None, None)]


def test_dates_go_to_the_query(db):
    got = asyncio.run(delisted.delisted_companies(start=D(2025, 1, 1), end=D(2026, 12, 31)))
    assert [r.symbol for r in got] == ["ZZTA"]
    assert db == [(delisted._DELISTED_SQL, None, D(2025, 1, 1), D(2026, 12, 31))]


def test_start_on_end_is_one_day(db):
    assert [r.symbol for r in asyncio.run(delisted.delisted_companies(start=D(2024, 3, 1), end=D(2024, 3, 1)))] == ["ZZ-B"]


@pytest.mark.parametrize("ticker", ["", "  ", 5])
def test_blank_ticker_raises_with_no_read(db, ticker):
    with pytest.raises(ValueError, match=r"is not a ticker$"):
        asyncio.run(delisted.delisted_companies(ticker))
    assert db == []


def test_start_after_end_raises_with_no_read(db):
    with pytest.raises(ValueError, match=r"^start must be on or before end$"):
        asyncio.run(delisted.delisted_companies(start=D(2026, 1, 2), end=D(2026, 1, 1)))
    assert db == []


def test_sql_selects_each_field_of_the_row_and_filters_with_the_three_arguments():
    select, rest = delisted._DELISTED_SQL.split("  FROM ")
    assert [c.strip() for c in select.removeprefix("\nSELECT ").split(",")] == list(delisted.Delisting.model_fields)
    assert rest == ("reference.delisted_companies\n WHERE ($1::text IS NULL OR symbol = $1)\n"
                    "   AND ($2::date IS NULL OR delisted_date >= $2)\n   AND ($3::date IS NULL OR delisted_date <= $3)\n"
                    " ORDER BY delisted_date, symbol\n")


def test_synthetic_mode_serves_made_up_delistings_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(delisted, "_read", delisted._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "reference"))
    importlib.import_module("_synthetic_delisted").use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(delisted.delisted_companies())
    assert [(r.delisted_date, r.symbol) for r in got] == sorted((r.delisted_date, r.symbol) for r in got)
    assert len(got) == 12
    assert [r.delisted_date for r in asyncio.run(delisted.delisted_companies("zzdc.l"))] == [D(2026, 2, 3), D(2026, 8, 14)]
    assert [r.symbol for r in asyncio.run(delisted.delisted_companies(start=D(2026, 12, 20)))] == ["ZZDD-F"]
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
