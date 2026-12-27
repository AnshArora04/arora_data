"""actively_trading(): the rule of the date, the refused dates, the symbol key, the answer for a symbol that did not
trade, and the SQL that it sends, with the database faked. The rows are made up: FMP data is not published."""
import asyncio
import datetime as dt
import importlib
import warnings
from pathlib import Path

import pytest

from arora_data import _db, actively_trading, usa_industry

D = dt.date
READ = D(2026, 8, 15)
ALWAYS = {"symbol": "ZZTA", "name": "Made-Up Alpha Inc.", "first_seen": D(2026, 6, 17), "inactive_since": None}
STOPPED = {"symbol": "ZZ-B", "name": None, "first_seen": D(2026, 7, 18), "inactive_since": D(2026, 9, 5)}
NEW = {"symbol": "ZZNEW", "name": "Made-Up New Inc.", "first_seen": D(2026, 8, 22), "inactive_since": None}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, as_of, key):
        assert sql == actively_trading._SQL
        reads.append((as_of, key))
        return [{**r, "read_date": READ} for r in (ALWAYS, STOPPED, NEW) if key in (None, r["symbol"])]

    monkeypatch.setattr(actively_trading, "_read", read)
    monkeypatch.setattr(actively_trading, "today_et", lambda: D(2026, 12, 26))
    return reads


def get(*args):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        return [s.symbol for s in asyncio.run(actively_trading.actively_trading(*args))]


@pytest.mark.parametrize(("as_of", "symbols"), [
    (D(2026, 7, 18), ["ZZTA", "ZZ-B"]),  # the first date, and the day of the first read of ZZ-B
    (D(2026, 8, 21), ["ZZTA", "ZZ-B"]),
    (D(2026, 8, 22), ["ZZTA", "ZZ-B", "ZZNEW"]),
    (D(2026, 9, 4), ["ZZTA", "ZZ-B", "ZZNEW"]),
    (D(2026, 9, 5), ["ZZTA", "ZZNEW"]),  # the read of this day did not have ZZ-B
    (D(2026, 12, 26), ["ZZTA", "ZZNEW"])])  # today
def test_the_symbols_of_a_date(db, as_of, symbols):
    assert get(as_of) == symbols and db == [(as_of, None)]


def test_each_row_has_the_date_of_the_read(db):
    (row,) = asyncio.run(actively_trading.actively_trading(D(2026, 8, 20), " zz.b "))
    assert row.model_dump() == {**STOPPED, "read_date": READ} and db == [(D(2026, 8, 20), "ZZ-B")]


@pytest.mark.parametrize(("as_of", "text"), [
    (D(2026, 7, 17), "^as_of 2026-07-17: the first date is 2026-07-18, because the earlier reads had nearly only US symbols$"),
    (D(2026, 12, 27), "^as_of 2026-12-27 is in the future$"),
    (dt.datetime(2026, 8, 15, tzinfo=dt.UTC), "give a date"), ("ZZTA", "^as_of 'ZZTA': give a date"), (None, "give a date")])
def test_a_refused_date_makes_no_read(db, as_of, text):
    with pytest.raises(ValueError, match=text):
        get(as_of)
    assert db == []


def test_a_call_with_no_date_fails():
    with pytest.raises(TypeError, match="as_of"):
        actively_trading.actively_trading()  # pyright: ignore[reportCallIssue]


@pytest.mark.parametrize(("as_of", "symbol", "text"), [
    (D(2026, 9, 5), "zz-b", "^ZZ-B did not trade on 2026-09-05: the read of 2026-09-05 did not have it any more$"),
    (D(2026, 8, 21), "ZZNEW", "^ZZNEW did not trade on 2026-08-21: the first read that had it is of 2026-08-22$")])
def test_a_symbol_that_did_not_trade_gives_no_row_and_its_dates(db, as_of, symbol, text):
    for _ in range(2):  # the second call from the same line warns too
        with pytest.warns(UserWarning, match=text):
            assert asyncio.run(actively_trading.actively_trading(as_of, symbol)) == []


@pytest.mark.parametrize("symbol", ["nope", "", "  ", 5])
def test_unknown_symbol_raises(db, symbol):
    with pytest.raises(ValueError, match="is not a symbol of reference.actively_trading_status$"):
        get(READ, symbol)
    assert db == [(READ, "NOPE" if symbol == "nope" else "")]  # None would read all the symbols


@pytest.mark.parametrize("part", [
    "SELECT symbol, name, first_seen_at::date AS first_seen, CASE WHEN NOT is_actively_trading THEN ingested_at::date END AS inactive_since,",
    "(VALUES (r.first_seen_at::date), (r.last_seen_at::date), (r.ingested_at::date)) read (day) WHERE read.day <= $1) AS read_date",
    "(SELECT max(read.day) FROM", "WHERE $2::text IS NULL OR symbol = $2"])
def test_sql_has_each_rule(part):
    assert part in " ".join(actively_trading._SQL.split())
    assert actively_trading._SQL.endswith("\n ORDER BY symbol\n")


def test_synthetic_mode_serves_made_up_symbols_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(actively_trading, "_read", actively_trading._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "reference"))
    importlib.import_module("_synthetic_actively_trading").use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(actively_trading.actively_trading(D(2026, 8, 20)))
    assert [s.symbol for s in got] == sorted(s.symbol for s in got) and len(got) == 9
    assert {s.read_date for s in got} == {D(2026, 8, 12)}
    assert asyncio.run(actively_trading.actively_trading(D(2026, 8, 20), "zz.b"))[0].name == "Synthetic ZZ-B"
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
