"""stock_list(): the symbol key, the unknown symbol, the row fields and the SQL that it sends, with the database faked.
The rows are made up: FMP data is not published."""
import asyncio
import datetime as dt
import importlib
from pathlib import Path

import pytest

from arora_data import _db, usa_industry, stock_list

ROW = {"symbol": "ZZTA", "name": "Made-Up Alpha Inc.", "as_of": dt.date(2026, 12, 19)}
DASHED = {"symbol": "ZZ-B", "name": None, "as_of": dt.date(2026, 8, 1)}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if sql == stock_list._SYMBOL_SQL:
            return [dict(r) for r in (ROW, DASHED) if r["symbol"] == args[0]]
        assert sql == stock_list._LIST_SQL
        return [dict(ROW), dict(DASHED)]

    monkeypatch.setattr(stock_list, "_read", read)
    return reads


def test_one_symbol(db):
    assert [s.model_dump() for s in asyncio.run(stock_list.stock_list("ZZTA"))] == [ROW]
    assert db == [(stock_list._SYMBOL_SQL, "ZZTA")]


def test_symbol_key(db):
    assert [s.symbol for s in asyncio.run(stock_list.stock_list(" zz.b "))] == ["ZZ-B"]
    assert db == [(stock_list._SYMBOL_SQL, "ZZ-B")]


def test_unknown_symbol_raises(db):
    with pytest.raises(ValueError, match=r"^'nope' is not a symbol of reference.stock_list$"):
        asyncio.run(stock_list.stock_list("nope"))
    assert db == [(stock_list._SYMBOL_SQL, "NOPE")]


@pytest.mark.parametrize("symbol", ["", "  ", 5])
def test_blank_symbol_raises_with_no_read(db, symbol):
    with pytest.raises(ValueError, match=r"is not a symbol of reference.stock_list$"):
        asyncio.run(stock_list.stock_list(symbol))
    assert db == []


def test_all_symbols(db):
    got = asyncio.run(stock_list.stock_list())
    assert [s.model_dump() for s in got] == [ROW, DASHED]
    assert db == [(stock_list._LIST_SQL,)]


@pytest.mark.parametrize(("sql", "end"), [(stock_list._SYMBOL_SQL, " WHERE symbol = $1\n"),
                                           (stock_list._LIST_SQL, " ORDER BY symbol\n")])
def test_sql_selects_each_field_of_the_row_and_the_eastern_date(sql, end):
    select, rest = sql.split("  FROM ")
    assert rest == f"reference.stock_list\n{end}"
    assert [c.strip() for c in select.removeprefix("\nSELECT ").split(",")] == [
        "symbol", "name", "ingested_at::date AS as_of"]
    assert list(stock_list.Stock.model_fields) == ["symbol", "name", "as_of"]


def test_synthetic_mode_serves_made_up_symbols_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(stock_list, "_read", stock_list._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "reference"))
    importlib.import_module("_synthetic_stock_list").use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(stock_list.stock_list())
    assert [s.symbol for s in got] == sorted(s.symbol for s in got) and len(got) == 10
    assert asyncio.run(stock_list.stock_list("brk.b"))[0].name == "Synthetic BRK-B"
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
