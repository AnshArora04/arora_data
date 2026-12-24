"""symbol_changes(): the ticker key, the old and the new symbol, the checks of the ticker, the row fields and the SQL
that it sends, with the database faked. The rows are made up: FMP data is not published."""
import asyncio
import datetime as dt
import importlib
from pathlib import Path

import pytest

from arora_data import _db, usa_industry, symbol_changes

D = dt.date
FIRST = {"old_symbol": "ZZA", "new_symbol": "ZZ-B", "change_date": D(2026, 3, 2), "company_name": "Made-Up Inc."}
THEN = {"old_symbol": "ZZ-B", "new_symbol": "ZZC", "change_date": D(2026, 9, 1), "company_name": None}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        assert sql == symbol_changes._CHANGES_SQL
        return [dict(r) for r in (FIRST, THEN) if args[0] in (None, r["old_symbol"], r["new_symbol"])]

    monkeypatch.setattr(symbol_changes, "_read", read)
    return reads


def test_all_changes(db):
    assert [r.model_dump() for r in asyncio.run(symbol_changes.symbol_changes())] == [FIRST, THEN]
    assert db == [(symbol_changes._CHANGES_SQL, None)]


def test_ticker_key_and_both_sides(db):
    assert [r.model_dump() for r in asyncio.run(symbol_changes.symbol_changes(" zz.b "))] == [FIRST, THEN]
    assert db == [(symbol_changes._CHANGES_SQL, "ZZ-B")]


def test_a_ticker_with_no_change_gives_an_empty_list(db):
    assert asyncio.run(symbol_changes.symbol_changes("aapl")) == []
    assert db == [(symbol_changes._CHANGES_SQL, "AAPL")]


@pytest.mark.parametrize("ticker", ["", "  ", 5])
def test_blank_ticker_raises_with_no_read(db, ticker):
    with pytest.raises(ValueError, match=r"is not a ticker$"):
        asyncio.run(symbol_changes.symbol_changes(ticker))
    assert db == []


def test_sql_selects_each_field_of_the_row_and_matches_the_old_or_the_new_symbol():
    select, rest = symbol_changes._CHANGES_SQL.split("  FROM ")
    assert [c.strip() for c in select.removeprefix("\nSELECT ").split(",")] == list(
        symbol_changes.SymbolChange.model_fields)
    assert rest == ("reference.symbol_changes\n WHERE ($1::text IS NULL OR old_symbol = $1 OR new_symbol = $1)\n"
                    " ORDER BY change_date, old_symbol\n")


def test_synthetic_mode_serves_made_up_changes_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(symbol_changes, "_read", symbol_changes._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "reference"))
    importlib.import_module("_synthetic_symbol_changes").use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(symbol_changes.symbol_changes())
    assert [(r.change_date, r.old_symbol) for r in got] == sorted((r.change_date, r.old_symbol) for r in got)
    assert len(got) == 8
    assert [r.new_symbol for r in asyncio.run(symbol_changes.symbol_changes("zzsa"))] == ["ZZSB", "ZZSC"]
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
