"""stock_list(): the symbol key, the unknown symbol, the row fields and the SQL that it sends, with the database faked.
The rows are made up: FMP data is not published."""
import asyncio
import datetime as dt
import importlib
from pathlib import Path

import pytest

from arora_data import _db, stock_list, usa_industry

US = {"ticker": "ZZ-B", "name": "Made-Up Alpha Inc.", "country": "US", "exchange": "MADEUP", "currency": "USD",
      "trades_now": True, "listing_ended": None, "new_ticker": None}
FOREIGN = {"ticker": "ZZTA.XX", "name": None, "country": None, "exchange": None, "currency": None, "trades_now": None,
           "listing_ended": None, "new_ticker": None}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, key):
        assert sql == stock_list._SQL
        reads.append(key)
        return [r | {"changed": None} for r in (US, FOREIGN) if key in (None, r["ticker"].replace(".", "-"))]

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
    "CASE WHEN e.delisted_date >= a.last_seen_at::date - 90 THEN e.delisted_date END AS listing_ended",
    "c.new_symbol AS new_ticker, c.change_date AS changed",
    "FROM reference.delisted_companies WHERE symbol = a.symbol AND NOT a.is_actively_trading ORDER BY ingested_at::date DESC, delisted_date DESC LIMIT 1) e ON true",
    "FROM reference.symbol_changes WHERE old_symbol = a.symbol AND NOT a.is_actively_trading AND change_date >= a.last_seen_at::date - 90 ORDER BY change_date DESC, id DESC LIMIT 1) c ON true",
    "WHERE $1::text IS NULL OR replace(x.ticker, '.', '-') = $1 ORDER BY x.ticker"])
def test_sql_has_each_rule(part):
    assert part in " ".join(stock_list._SQL.split())


def test_sql_selects_each_field_of_the_row():
    select = stock_list._SQL.split("  FROM ")[0].removeprefix("\nSELECT ").strip()
    assert [c.split(" AS ")[-1].split(".")[-1].strip() for c in select.split(",")] == [*stock_list.Stock.model_fields, "changed"]
    assert "a.is_actively_trading AS trades_now" in select


MOVED = dt.date(2030, 3, 4)


def day(days):
    return None if days is None else MOVED + dt.timedelta(days)


def one_row(monkeypatch, ended, new, changed):
    row = US | {"trades_now": False, "listing_ended": day(ended), "new_ticker": new}

    async def read(sql, key):
        return [row | {"changed": day(changed)}]

    monkeypatch.setattr(stock_list, "_read", read)
    return row


@pytest.mark.parametrize(("ended", "changed", "want"), [
    (9, 0, 0), (0, 9, 0), (0, 0, 0), (0, None, 0), (None, 9, 9), (None, None, None)])
def test_the_end_is_the_earlier_of_the_end_day_and_the_new_ticker(monkeypatch, ended, changed, want):
    row = one_row(monkeypatch, ended, None if changed is None else "ZZQ", changed)
    assert get() == get("ZZ-B") == [row | {"listing_ended": day(want)}]


@pytest.mark.parametrize(("ended", "changed", "is_move", "want"), [
    (0, None, True, None), (5, None, True, None), (-5, None, True, None), (6, None, False, 6), (-6, None, False, -6),
    (0, 40, True, 40), (0, 0, True, 0), (60, 40, False, 40), (None, 40, False, 40), (None, None, False, None)])
def test_a_move_to_txse_is_not_an_end(monkeypatch, ended, changed, is_move, want):
    # A new ticker long after the move: the stock stopped under this ticker on the day of the new one.
    new = None if changed is None else "ZZQ"
    row = one_row(monkeypatch, ended, new, changed) | {"listing_ended": day(want)}
    monkeypatch.setattr(stock_list, "_TXSE", {"ZZ-B": MOVED})
    assert get() == get("ZZ-B") == [row | {"exchange": "TXSE", "trades_now": new is None} if is_move else row]


def test_the_two_parts_of_the_union_have_the_same_columns():
    us, foreign = (" ".join(part.split()) for part in stock_list._SQL.split("UNION ALL"))
    assert us.split("(SELECT t.ticker, ")[1].startswith("p.country, p.exchange, p.currency, coalesce(")
    assert foreign.startswith("SELECT ticker, country, exchange, currency, name FROM")


def test_synthetic_mode_serves_made_up_stocks_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(stock_list, "_read", stock_list._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks"))
    importlib.import_module("_synthetic_stock_list").use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    tickers = [s["ticker"] for s in get()]
    assert tickers == sorted(tickers) and len(tickers) == 12
    assert get("sap-de")[0]["name"] == "Synthetic SAP.DE"
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
