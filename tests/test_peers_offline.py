"""fmp_stock_peers(): the ticker key, the blank ticker, the row fields and the SQL, with the database faked. The rows
are made up: FMP data is not published."""
import asyncio
import importlib
import datetime as dt
import warnings
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, usa_industry, peers


def selected(sql):
    """The output names of the SELECT list of sql."""
    select = sql.split("  FROM ")[0].removeprefix("\nSELECT ")
    return [c.split()[-1].removeprefix("s.") for c in select.replace("\n", " ").split(",")]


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
        return [{"profile_cap": None, **r} for r in ROWS if r["ticker"] == args[0]]

    monkeypatch.setattr(peers, "_read", read)
    monkeypatch.setattr(peers, "today_et", lambda: dt.date(2026, 12, 30))
    return reads


def test_stock_peers(db):
    got = asyncio.run(peers.fmp_stock_peers("ZZTA"))
    assert [p.model_dump() for p in got] == [ROWS[0]]
    assert db == [(peers._PEERS_SQL, "ZZTA")]


def test_ticker_key(db):
    assert [p.peer_ticker for p in asyncio.run(peers.fmp_stock_peers(" zz.b "))] == ["ZZTA"]
    assert db == [(peers._PEERS_SQL, "ZZ-B")]


@pytest.mark.parametrize(("today", "all_reads", "warned"), [
    (dt.date(2027, 1, 17), False, False), (dt.date(2027, 1, 18), False, True), (dt.date(2027, 1, 18), True, True)])
def test_a_newest_read_of_more_than_30_days_gives_a_warning(db, monkeypatch, today, all_reads, warned):
    monkeypatch.setattr(peers, "today_et", lambda: today)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert len(asyncio.run(peers.fmp_stock_peers("ZZTA", all_reads))) == 1
    assert [str(w.message) for w in caught] == ["ZZTA: the newest read of the peers is of 2026-12-18"] * warned


def test_a_ticker_with_no_peers_gives_an_empty_list(db):
    assert asyncio.run(peers.fmp_stock_peers("NOPE")) == []


@pytest.mark.parametrize("ticker", ["", "  ", None, 5])
def test_blank_ticker_raises_with_no_read(db, ticker):
    with pytest.raises(ValueError, match=r"^give a ticker"):
        asyncio.run(peers.fmp_stock_peers(ticker))
    assert db == []


def test_sql_reads_one_ticker_and_selects_each_field_of_the_row():
    assert peers._PEERS_SQL.endswith(
        "  FROM reference.stock_peers s\n"
        "  LEFT JOIN reference.company_profiles p ON p.ticker = s.peer_ticker AND p.ingested_at::date = s.ingested_at::date\n"
        " WHERE s.ticker = $1\n ORDER BY s.peer_ticker\n")
    assert "s.ingested_at::date AS as_of" in peers._PEERS_SQL and "p.market_cap AS profile_cap" in peers._PEERS_SQL
    assert selected(peers._PEERS_SQL) == [*peers.StockPeer.model_fields, "profile_cap"]


@pytest.mark.parametrize(("cap", "profile", "shown"), [
    ("80", "100", True), ("79.99", "100", False), ("125", "100", True), ("125.01", "100", False),
    ("5", None, True), ("5", "0", True), ("0", None, False), ("0", "100", False), (None, "100", False)])
def test_a_market_cap_far_from_the_profile_of_the_same_day_is_none(db, monkeypatch, cap, profile, shown):
    async def caller():
        return await peers.fmp_stock_peers("ZZTA")

    stored, other = (v if v is None else Decimal(v) for v in (cap, profile))
    monkeypatch.setitem(ROWS[0], "peer_market_cap", stored)
    monkeypatch.setitem(ROWS[0], "profile_cap", other)
    for field in ("ticker", "as_of"):  # a second peer of the same read, with no market cap and no profile
        monkeypatch.setitem(ROWS[1], field, ROWS[0][field])
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        peer, other_peer = asyncio.run(caller())
    assert peer.peer_market_cap == (stored if shown else None) and peer.peer_price == Decimal("10.5")
    assert other_peer.peer_market_cap is None
    assert [(str(w.message), w.filename) for w in caught] == [
        ("ZZTA: the market cap of ZZTB is too far from the one in the profile of the peer: it is None", __file__)
    ] * (not shown and bool(stored))  # a 0 or no market cap of FMP gives no warning


def test_one_warning_names_each_peer_whose_market_cap_is_none(db, monkeypatch):
    for row in ROWS:
        for field, value in (("ticker", "ZZTA"), ("peer_market_cap", Decimal(9)), ("profile_cap", Decimal(1)),
                             ("as_of", dt.date(2026, 12, 18))):
            monkeypatch.setitem(row, field, value)
    with pytest.warns(UserWarning, match=r"^ZZTA: the market cap of ZZTB, ZZTA is too far") as caught:
        got = asyncio.run(peers.fmp_stock_peers("ZZTA"))
    assert len(caught) == 1 and [p.peer_market_cap for p in got] == [None, None]


def test_synthetic_mode_serves_made_up_rows_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(peers, "_read", peers._read)
    monkeypatch.setattr(peers, "today_et", peers.today_et)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks"))
    synthetic = importlib.import_module("_synthetic_peers")  # the notebook folder is not a package

    synthetic.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(peers.fmp_stock_peers("aapl", all_reads=True))
    assert [p.ticker for p in got] == ["AAPL"] * 6 and "AAPL" not in [p.peer_ticker for p in got]
    assert peers.today_et() == dt.date(2026, 12, 18)  # else the made-up reads get old, and each call warns
    # ZZA is made up: its market cap is far from its profile of the same day.
    assert [p.peer_ticker for p in got if p.peer_market_cap is None] == ["ZZA"]
    assert {p.as_of for p in got} == {dt.date(2026, 12, 18), dt.date(2026, 10, 4)}
    newest = asyncio.run(peers.fmp_stock_peers("aapl"))
    assert newest == [p for p in got if p.as_of == dt.date(2026, 12, 18)] and 0 < len(newest) < 6
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod


def test_the_default_gives_the_newest_read_only_and_all_reads_gives_every_row(db, monkeypatch):
    # Operator decision of 2026-12-20: by default only the peers of the newest read.
    old = {**ROWS[0], "peer_ticker": "ZZTC", "as_of": dt.date(2026, 10, 4)}
    ROWS.append(old)
    try:
        assert [p.peer_ticker for p in asyncio.run(peers.fmp_stock_peers("ZZTA"))] == ["ZZTB"]
        assert [p.peer_ticker for p in asyncio.run(peers.fmp_stock_peers("ZZTA", all_reads=True))] == ["ZZTB", "ZZTC"]
        assert [p.peer_ticker for p in asyncio.run(peers.fmp_stock_peers("ZZ-B"))] == ["ZZTA"]  # one read: all of it
    finally:
        ROWS.remove(old)
