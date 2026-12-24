"""cusip_tickers(): the cusip and ticker keys, the forms of a share class, the errors, the SQL and the synthetic switch,
with the database faked. The rows are made up."""
import asyncio
from pathlib import Path

import pytest

from arora_data import _db, cusip, usa_industry

SEC = {"cusip": "000000001", "ticker": "ZZ-B", "name": "MADE-UP INC", "security_class": "CL B", "exchange": None,
       "list_status": "", "list_quarter": "2026q2", "resolution": "anchor", "source": "sec"}
FIGI = {**SEC, "ticker": "ZZ/B", "security_class": "Common Stock", "exchange": "US", "list_status": None,
        "list_quarter": None, "resolution": None, "source": "openfigi"}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        return [dict(SEC), dict(FIGI)]

    monkeypatch.setattr(cusip, "_read", read)
    return reads


def test_by_cusip(db):
    got = asyncio.run(cusip.cusip_tickers(" 00000000a "))
    assert [r.model_dump() for r in got] == [SEC, FIGI]
    assert db == [(cusip._SQL, "00000000A", [])]


@pytest.mark.parametrize("ticker", ["zz.b", " ZZ-B ", "zz/b"])
def test_by_ticker_matches_each_form_of_the_class(db, ticker):
    asyncio.run(cusip.cusip_tickers(ticker=ticker))
    assert db == [(cusip._SQL, None, ["ZZ-B", "ZZ.B", "ZZ/B"])]


def test_a_ticker_with_no_class_has_one_form(db):
    asyncio.run(cusip.cusip_tickers(ticker="aapl"))
    assert db == [(cusip._SQL, None, ["AAPL"])]


@pytest.mark.parametrize("kwargs", [{}, {"cusip": "037833100", "ticker": "AAPL"}])
def test_give_one_key(db, kwargs):
    with pytest.raises(ValueError, match="^give a cusip or a ticker, not both$"):
        asyncio.run(cusip.cusip_tickers(**kwargs))
    assert db == []


@pytest.mark.parametrize(("kwargs", "kind"), [({"cusip": " "}, "cusip"), ({"ticker": ""}, "ticker"),
                                              ({"ticker": 5}, "ticker")])
def test_blank_key_raises(db, kwargs, kind):
    with pytest.raises(ValueError, match=rf"is not a {kind}$"):
        asyncio.run(cusip.cusip_tickers(**kwargs))
    assert db == []


def test_sql_reads_both_maps_with_the_sec_rows_first():
    sec, figi = cusip._SQL.split("UNION ALL")
    assert sec.endswith("  FROM reference.sec_cusip_ticker_map\n WHERE cusip = $1 OR ticker = ANY($2)\n")
    assert figi.endswith("  FROM reference.cusip_ticker_map\n WHERE resolved AND (cusip = $1 OR ticker = ANY($2))\n"
                         " ORDER BY source DESC, cusip, ticker\n")
    select = sec.split("  FROM ")[0].removeprefix("\nSELECT ")
    assert [c.split()[-1] for c in select.split(",")] == list(cusip.CusipTicker.model_fields)
    assert "'sec' AS source" in sec and "'openfigi'\n" in figi


def test_synthetic_mode_serves_made_up_maps_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(cusip, "_read", cusip._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "reference"))
    import _synthetic_cusip as synthetic  # pyright: ignore[reportMissingImports] - on sys.path only at run time

    synthetic.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    brk = asyncio.run(cusip.cusip_tickers(ticker="brk.b"))
    assert [(r.ticker, r.source) for r in brk] == [("BRK-B", "sec"), ("BRK/B", "openfigi")]
    assert [r.source for r in asyncio.run(cusip.cusip_tickers(brk[0].cusip))] == ["sec", "openfigi"]
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
