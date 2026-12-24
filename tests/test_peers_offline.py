"""stock_peers(): the ticker key, the blank ticker, the row fields and the SQL, with the database faked. The rows are made up: FMP data is not published."""
import asyncio
import importlib
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, usa_industry, peers


def selected(sql):
    """The output names of the SELECT list of sql."""
    select = sql.split("  FROM ")[0].removeprefix("\nSELECT ")
    return [c.split()[-1] for c in select.replace("\n", " ").split(",")]

ROWS = [{"ticker": "ZZTA", "peer_ticker": "ZZTB", "peer_name": "Made-Up Beta", "peer_price": Decimal("10.5"),
         "peer_market_cap": Decimal("1000000.00"), "as_of": dt.date(2026, 12, 18)},
        {"ticker": "ZZ-B", "peer_ticker": "ZZTA", "peer_name": None, "peer_price": None, "peer_market_cap": None,
         "as_of": dt.date(2026, 10, 4)}]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        assert sql == peers._PEERS_SQL
        return [dict(r) for r in ROWS if r["ticker"] == args[0]]

    monkeypatch.setattr(peers, "_read", read)
    return reads


def test_stock_peers(db):
    got = asyncio.run(peers.stock_peers("ZZTA"))
    assert [p.model_dump() for p in got] == [ROWS[0]]
    assert db == [(peers._PEERS_SQL, "ZZTA")]


def test_ticker_key(db):
    assert [p.peer_ticker for p in asyncio.run(peers.stock_peers(" zz.b "))] == ["ZZTA"]
    assert db == [(peers._PEERS_SQL, "ZZ-B")]


def test_a_ticker_with_no_peers_gives_an_empty_list(db):
    assert asyncio.run(peers.stock_peers("NOPE")) == []


@pytest.mark.parametrize("ticker", ["", "  ", None, 5])
def test_blank_ticker_raises_with_no_read(db, ticker):
    with pytest.raises(ValueError, match=r"^give a ticker"):
        asyncio.run(peers.stock_peers(ticker))
    assert db == []


def test_sql_reads_one_ticker_and_selects_each_field_of_the_row():
    assert peers._PEERS_SQL.endswith("  FROM reference.stock_peers\n WHERE ticker = $1\n ORDER BY peer_ticker\n")
    assert "ingested_at::date AS as_of" in peers._PEERS_SQL
    assert selected(peers._PEERS_SQL) == list(peers.StockPeer.model_fields)


def test_synthetic_mode_serves_made_up_rows_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(peers, "_read", peers._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "reference"))
    synthetic = importlib.import_module("_synthetic_peers")  # the notebook folder is not a package

    synthetic.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(peers.stock_peers("aapl", all_reads=True))
    assert [p.ticker for p in got] == ["AAPL"] * 5 and "AAPL" not in [p.peer_ticker for p in got]
    assert {p.as_of for p in got} == {dt.date(2026, 12, 18), dt.date(2026, 10, 4)}
    newest = asyncio.run(peers.stock_peers("aapl"))
    assert newest == [p for p in got if p.as_of == dt.date(2026, 12, 18)] and 0 < len(newest) < 5
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod


def test_the_default_gives_the_newest_read_only_and_all_reads_gives_every_row(db, monkeypatch):
    # Operator decision of 2026-12-20: by default only the peers of the newest read.
    old = {**ROWS[0], "peer_ticker": "ZZTC", "as_of": dt.date(2026, 10, 4)}
    ROWS.append(old)
    try:
        assert [p.peer_ticker for p in asyncio.run(peers.stock_peers("ZZTA"))] == ["ZZTB"]
        assert [p.peer_ticker for p in asyncio.run(peers.stock_peers("ZZTA", all_reads=True))] == ["ZZTB", "ZZTC"]
        assert [p.peer_ticker for p in asyncio.run(peers.stock_peers("ZZ-B"))] == ["ZZTA"]  # one read: all of it
    finally:
        ROWS.remove(old)
