"""actively_trading(): the symbol key, the unknown symbol, the row fields and the SQL that it sends, with the database
faked. The rows are made up: FMP data is not published."""
import asyncio
import datetime as dt
import importlib
from pathlib import Path

import pytest

from arora_data import _db, actively_trading, usa_industry

ROW = {"symbol": "ZZTA", "name": "Made-Up Alpha Inc.", "is_actively_trading": True, "first_seen": dt.date(2026, 6, 17),
       "last_seen": dt.date(2026, 12, 19), "inactive_since": None}
GONE = {"symbol": "ZZ-B", "name": None, "is_actively_trading": False, "first_seen": dt.date(2026, 7, 18),
        "last_seen": dt.date(2026, 11, 28), "inactive_since": dt.date(2026, 12, 5)}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if sql == actively_trading._SYMBOL_SQL:
            return [dict(r) for r in (ROW, GONE) if r["symbol"] == args[0]]
        assert sql == actively_trading._LIST_SQL
        return [dict(ROW), dict(GONE)]

    monkeypatch.setattr(actively_trading, "_read", read)
    return reads


def test_one_symbol(db):
    assert [s.model_dump() for s in asyncio.run(actively_trading.actively_trading("ZZTA"))] == [ROW]
    assert db == [(actively_trading._SYMBOL_SQL, "ZZTA")]


def test_symbol_key(db):
    assert [s.model_dump() for s in asyncio.run(actively_trading.actively_trading(" zz.b "))] == [GONE]
    assert db == [(actively_trading._SYMBOL_SQL, "ZZ-B")]


def test_unknown_symbol_raises(db):
    with pytest.raises(ValueError, match=r"^'nope' is not a symbol of reference.actively_trading_status$"):
        asyncio.run(actively_trading.actively_trading("nope"))
    assert db == [(actively_trading._SYMBOL_SQL, "NOPE")]


@pytest.mark.parametrize("symbol", ["", "  ", 5])
def test_blank_symbol_raises_with_no_read(db, symbol):
    with pytest.raises(ValueError, match=r"is not a symbol of reference.actively_trading_status$"):
        asyncio.run(actively_trading.actively_trading(symbol))
    assert db == []


def test_all_symbols(db):
    assert [s.model_dump() for s in asyncio.run(actively_trading.actively_trading())] == [ROW, GONE]
    assert db == [(actively_trading._LIST_SQL,)]


@pytest.mark.parametrize(("sql", "end"), [(actively_trading._SYMBOL_SQL, " WHERE symbol = $1\n"),
                                           (actively_trading._LIST_SQL, " ORDER BY symbol\n")])
def test_sql_selects_each_field_of_the_row_and_the_eastern_dates(sql, end):
    select, rest = sql.split("  FROM ")
    assert rest == f"reference.actively_trading_status\n{end}"
    assert [c.strip() for c in select.removeprefix("\nSELECT ").split(",")] == [
        "symbol", "name", "is_actively_trading", "first_seen_at::date AS first_seen", "last_seen_at::date AS last_seen",
        "CASE WHEN NOT is_actively_trading THEN ingested_at::date END AS inactive_since"]
    assert list(actively_trading.TradingStatus.model_fields) == [
        "symbol", "name", "is_actively_trading", "first_seen", "last_seen", "inactive_since"]


def test_synthetic_mode_serves_made_up_symbols_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(actively_trading, "_read", actively_trading._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "reference"))
    importlib.import_module("_synthetic_actively_trading").use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(actively_trading.actively_trading())
    assert [s.symbol for s in got] == sorted(s.symbol for s in got) and len(got) == 10
    assert all((s.inactive_since is None) == s.is_actively_trading for s in got)
    assert asyncio.run(actively_trading.actively_trading("brk.b"))[0].name == "Synthetic BRK-B"
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
