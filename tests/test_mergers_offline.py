"""usa_mergers_acquisitions(): the ticker key, the date range and its defaults, the row fields and the SQL, with the database faked. The rows are made up: FMP data is not published."""
import asyncio
import importlib
import datetime as dt
from pathlib import Path

import pytest

from arora_data import _db, usa_industry, mergers


def selected(sql):
    """The output names of the SELECT list of sql."""
    select = sql.split("  FROM ")[0].removeprefix("\nSELECT ")
    return [c.split()[-1] for c in select.replace("\n", " ").split(",")]

ROW = {"symbol": "ZZTA", "company_name": "MADE-UP ALPHA", "cik": "0000000001", "targeted_company_name": "Made-Up Beta",
       "targeted_symbol": "ZZ-B", "targeted_cik": None, "transaction_date": dt.date(2026, 12, 17),
       "accepted_date": dt.datetime(2026, 12, 17, 16, 16, 41), "link": "https://example.com/s4.htm"}  # noqa: DTZ001
FIRST, LAST = dt.date(1, 1, 1), dt.date(9999, 12, 31)


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        return [dict(ROW)]

    monkeypatch.setattr(mergers, "_read", read)
    return reads


def test_all_filings_with_no_limit(db):
    got = asyncio.run(mergers.usa_mergers_acquisitions())
    assert [r.model_dump() for r in got] == [ROW]
    assert db == [(mergers._ALL_SQL, FIRST, LAST)]


def test_ticker_and_range(db):
    asyncio.run(mergers.usa_mergers_acquisitions(" zz.b ", dt.date(2020, 1, 1), dt.date(2020, 12, 31)))
    assert db == [(mergers._TICKER_SQL, dt.date(2020, 1, 1), dt.date(2020, 12, 31), "ZZ-B")]


def test_one_side_of_the_range(db):
    asyncio.run(mergers.usa_mergers_acquisitions(start=dt.date(2020, 1, 1)))
    asyncio.run(mergers.usa_mergers_acquisitions("ZZTA", end=dt.date(2020, 1, 1)))
    assert db == [(mergers._ALL_SQL, dt.date(2020, 1, 1), LAST), (mergers._TICKER_SQL, FIRST, dt.date(2020, 1, 1), "ZZTA")]


def test_start_after_end_raises(db):
    with pytest.raises(ValueError, match="^start must be on or before end$"):
        asyncio.run(mergers.usa_mergers_acquisitions(start=dt.date(2020, 1, 2), end=dt.date(2020, 1, 1)))
    assert db == []


@pytest.mark.parametrize("ticker", ["", "  ", 5])
def test_blank_ticker_raises_with_no_read(db, ticker):
    with pytest.raises(ValueError, match=r"^give a ticker"):
        asyncio.run(mergers.usa_mergers_acquisitions(ticker))
    assert db == []


def test_sql_selects_each_field_of_the_row_and_matches_both_sides():
    end = " AND transaction_date >= $1 AND transaction_date <= $2\n ORDER BY transaction_date, accepted_date, symbol, targeted_company_name, id\n"
    assert mergers._ALL_SQL.endswith("  FROM reference.mergers_acquisitions\n WHERE" + end.removeprefix(" AND"))
    assert mergers._TICKER_SQL.endswith("  FROM reference.mergers_acquisitions\n WHERE (symbol = $3 OR targeted_symbol = $3)" + end)
    assert selected(mergers._ALL_SQL) == selected(mergers._TICKER_SQL) == list(mergers.MergerFiling.model_fields)


def test_synthetic_mode_serves_made_up_rows_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(mergers, "_read", mergers._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "reference"))
    synthetic = importlib.import_module("_synthetic_mergers")  # the notebook folder is not a package

    synthetic.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    every = asyncio.run(mergers.usa_mergers_acquisitions())
    assert len(every) == 60 and [r.transaction_date for r in every] == sorted(r.transaction_date for r in every)
    got = asyncio.run(mergers.usa_mergers_acquisitions("msft", dt.date(2000, 1, 1), dt.date(2015, 12, 31)))
    assert got and all("MSFT" in (r.symbol, r.targeted_symbol) for r in got)
    assert all(dt.date(2000, 1, 1) <= r.transaction_date <= dt.date(2015, 12, 31) for r in got)
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
