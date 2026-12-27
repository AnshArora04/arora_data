"""stock_list(): the symbol key, the unknown symbol, the row fields and the SQL that it sends, with the database faked.
The rows are made up: FMP data is not published."""
import asyncio
import importlib
from pathlib import Path

import pytest

from arora_data import _db, stock_list, usa_industry

US = {"ticker": "ZZ-B", "name": "Made-Up Alpha Inc.", "country": "US", "exchange": "MADEUP", "currency": "USD",
      "trades_now": True}
FOREIGN = {"ticker": "ZZTA.XX", "name": None, "country": None, "exchange": None, "currency": None, "trades_now": None}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, key):
        assert sql == stock_list._SQL
        reads.append(key)
        return [dict(r) for r in (US, FOREIGN) if key in (None, r["ticker"].replace(".", "-"))]

    monkeypatch.setattr(stock_list, "_read", read)
    return reads


def get(*args):
    return [s.model_dump() for s in asyncio.run(stock_list.stock_list(*args))]


def test_all_stocks(db):
    assert get() == [US, FOREIGN] and db == [None]


@pytest.mark.parametrize(("symbol", "row"), [(" zz.b ", US), ("ZZ-B", US), ("zzta.xx", FOREIGN), ("ZZTA-XX", FOREIGN)])
def test_one_symbol_in_both_forms(db, symbol, row):
    assert get(symbol) == [row]


def test_unknown_symbol_raises(db):
    with pytest.raises(ValueError, match=r"^'nope' is not a stock with daily prices in our database \(for an ETF"):
        get("nope")
    assert db == ["NOPE"]


@pytest.mark.parametrize("symbol", ["", "  ", 5])
def test_blank_symbol_raises_with_no_read(db, symbol):
    # None as the key would give all the stocks.
    with pytest.raises(ValueError, match="is not a stock with daily prices"):
        get(symbol)
    assert db == []


@pytest.mark.parametrize("part", [
    "coalesce(p.company_name, (SELECT s.name FROM reference.stock_list s WHERE s.symbol = t.ticker)) AS name",
    "LEFT JOIN reference.company_profiles p ON p.ticker = t.ticker",
    "WHERE p.is_etf IS NOT TRUE AND (SELECT true FROM market.daily_prices d WHERE d.region = 'us' AND d.ticker = t.ticker AND d.date >= DATE '2026-01-01' LIMIT 1)",
    "UNION ALL SELECT ticker, country, exchange, currency, name FROM reference.international_listings) x",
    "LEFT JOIN reference.actively_trading_status a ON a.symbol = replace(x.ticker, '.', '-')",
    "WHERE $1::text IS NULL OR replace(x.ticker, '.', '-') = $1 ORDER BY x.ticker"])
def test_sql_has_each_rule(part):
    assert part in " ".join(stock_list._SQL.split())


def test_sql_selects_each_field_of_the_row():
    select = stock_list._SQL.split("  FROM ")[0].removeprefix("\nSELECT ").strip()
    assert [c.split(".")[-1].split(" AS ")[-1] for c in select.split(", ")] == list(stock_list.Stock.model_fields)
    assert "a.is_actively_trading AS trades_now" in select


def test_the_two_parts_of_the_union_have_the_same_columns():
    us, foreign = (" ".join(part.split()) for part in stock_list._SQL.split("UNION ALL"))
    assert us.split("(SELECT t.ticker, ")[1].startswith("p.country, p.exchange, p.currency, coalesce(")
    assert foreign.startswith("SELECT ticker, country, exchange, currency, name FROM")


def test_synthetic_mode_serves_made_up_stocks_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(stock_list, "_read", stock_list._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "reference"))
    importlib.import_module("_synthetic_stock_list").use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    tickers = [s["ticker"] for s in get()]
    assert tickers == sorted(tickers) and len(tickers) == 12
    assert get("sap-de")[0]["name"] == "Synthetic SAP.DE"
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
