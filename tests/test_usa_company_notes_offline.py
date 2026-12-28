"""usa_company_notes(): the ticker key, the blank ticker, the row fields and the SQL, with the database faked. The rows are made up: FMP data is not published."""
import asyncio
import importlib
import datetime as dt
from pathlib import Path

import pytest

from arora_data import _db, usa_industry, usa_company_notes


def selected(sql):
    """The output names of the SELECT list of sql."""
    select = sql.split("  FROM ")[0].removeprefix("\nSELECT ")
    return [c.split()[-1] for c in select.replace("\n", " ").split(",")]

ROW = {"ticker": "ZZ-B", "cik": "0000000001", "title": "2.500% Notes due 2030", "note_symbol": "ZZ-B",
       "exchange": None, "as_of": dt.date(2026, 10, 28)}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        assert sql == usa_company_notes._NOTES_SQL
        return [dict(ROW)] if args[0] == "ZZ-B" else []

    monkeypatch.setattr(usa_company_notes, "_read", read)
    return reads


def test_company_notes_and_the_ticker_key(db):
    got = asyncio.run(usa_company_notes.usa_company_notes(" zz.b "))
    assert [r.model_dump() for r in got] == [ROW]
    assert db == [(usa_company_notes._NOTES_SQL, "ZZ-B")]


def test_a_ticker_with_no_notes_gives_an_empty_list(db):
    assert asyncio.run(usa_company_notes.usa_company_notes("NOPE")) == []


@pytest.mark.parametrize("ticker", ["", "  ", None, 5])
def test_blank_ticker_raises_with_no_read(db, ticker):
    with pytest.raises(ValueError, match=r"^give a ticker"):
        asyncio.run(usa_company_notes.usa_company_notes(ticker))
    assert db == []


def test_sql_reads_the_newest_read_of_one_ticker_and_selects_each_field_of_the_row():
    assert usa_company_notes._NOTES_SQL.endswith(
        "  FROM reference.company_notes\n WHERE ticker = $1\n"
        "   AND ingested_at::date = (SELECT max(ingested_at)::date FROM reference.company_notes WHERE ticker = $1)\n"
        " ORDER BY title, note_symbol\n")
    assert "\nSELECT ticker, cik, title, note_symbol, exchange, ingested_at::date AS as_of\n" in usa_company_notes._NOTES_SQL
    assert selected(usa_company_notes._NOTES_SQL) == list(usa_company_notes.CompanyNote.model_fields)


def test_synthetic_mode_serves_made_up_rows_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(usa_company_notes, "_read", usa_company_notes._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "reference"))
    synthetic = importlib.import_module("_synthetic_usa_company_notes")  # the notebook folder is not a package

    synthetic.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(usa_company_notes.usa_company_notes("aapl"))
    assert len(got) == 7 and {r.ticker for r in got} == {"AAPL"}
    assert asyncio.run(usa_company_notes.usa_company_notes("MSFT")) == []
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
