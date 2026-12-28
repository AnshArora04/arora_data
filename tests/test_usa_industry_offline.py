"""usa_industry() and usa_industries(): the ticker key, the lookup order (the tickers of filings.sec_companies, then the
latest filing), the unknown ticker, the note when filings.sec_companies has no row for the CIK, the note on an old
ticker, with the database faked."""
import asyncio
import importlib
from pathlib import Path

import pytest

from arora_data import _db, symbol_changes, usa_industry

# SEC labels of 2026-12-06 (AAPL: CIK 0000320193, SIC 3571). AAPL is loaded and BRK-B is not.
AAPL = {"ticker": "AAPL", "cik": "0000320193", "name": "Apple Inc.", "sic_code": "3571",
        "industry_title": "ELECTRONIC COMPUTERS", "office": "Office of Technology", "loaded": True, "sec_tickers": ["AAPL"]}
BRK = {"ticker": "BRK-B", "cik": "0001067983", "name": None, "sic_code": None, "industry_title": None, "office": None,
       "loaded": False, "sec_tickers": None}
# The tickers of filings.sec_companies (2026-12-11). PFBC has no filing; SEC gives no SIC code. The made-up AAPL row has
# another CIK than the AAPL filings, so a test sees which table gave the result.
PFBC = {"ticker": "PFBC", "cik": "0001492165", "name": "Preferred Bank", "sic_code": None, "industry_title": None,
        "office": None, "loaded": True, "sec_tickers": ["PFBC"]}
AAPL_SEC = {**AAPL, "cik": "0009999999"}
# Made-up companies that only a filing finds: the SEC lists other tickers for the first, and none is stored for the other.
RENAMED = {**AAPL, "ticker": "ZZOLD", "cik": "0009000006", "sec_tickers": ["ZZNEW", "ZZNEW-WT"]}
GONE = {**AAPL, "ticker": "ZZGONE", "cik": "0009000007", "sec_tickers": None}
CODES = [{"sic_code": "100", "industry_title": "AGRICULTURAL PRODUCTION-CROPS",
          "office": "Industrial Applications and Services", "companies": None}]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if sql == usa_industry._SEC_TICKER_SQL:
            return [dict(r) for r in (PFBC, AAPL_SEC) if r["ticker"] == args[0]]
        if sql == usa_industry._INDUSTRY_SQL:
            return [dict(r) for r in (AAPL, BRK, RENAMED, GONE) if r["ticker"] == args[0]]
        assert sql == usa_industry._INDUSTRIES_SQL
        return CODES

    monkeypatch.setattr(usa_industry, "_read", read)
    return reads


def test_industry_takes_the_tickers_of_sec_companies_first(db):
    got = asyncio.run(usa_industry.usa_industry("AAPL"))
    assert (got.cik, got.sic_code, got.industry_title, got.office, got.note) == (
        "0009999999", "3571", "ELECTRONIC COMPUTERS", "Office of Technology", None)
    assert db == [(usa_industry._SEC_TICKER_SQL, "AAPL")]


def test_industry_of_a_company_with_no_filing_and_no_sec_sic_code(db):
    got = asyncio.run(usa_industry.usa_industry("pfbc"))
    assert (got.ticker, got.cik, got.name, got.sic_code, got.industry_title, got.note) == (
        "PFBC", "0001492165", "Preferred Bank", None, None, None)
    assert db == [(usa_industry._SEC_TICKER_SQL, "PFBC")]


def test_industry_falls_back_to_the_latest_filing_and_gives_a_note_not_an_error(db):
    got = asyncio.run(usa_industry.usa_industry("BRK-B"))
    assert (got.cik, got.sic_code, got.industry_title) == ("0001067983", None, None)
    assert got.note == "filings.sec_companies has no row for CIK 0001067983: no SIC code"
    assert db == [(usa_industry._SEC_TICKER_SQL, "BRK-B"), (usa_industry._INDUSTRY_SQL, "BRK-B")]


@pytest.mark.parametrize(("ticker", "listed"), [
    ("zzold", "ZZOLD comes from a filing and can be an old ticker: the SEC lists ZZNEW, ZZNEW-WT, not ZZOLD, for CIK 0009000006"),
    ("ZZGONE", "ZZGONE comes from a filing and can be an old ticker: no SEC ticker is stored for CIK 0009000007")])
def test_industry_of_an_old_ticker_gives_a_note_with_the_tickers_of_the_sec(db, ticker, listed):
    got = asyncio.run(usa_industry.usa_industry(ticker))
    assert (got.sic_code, got.note) == ("3571", listed)


def test_industry_ticker_key(db):
    assert asyncio.run(usa_industry.usa_industry(" brk.b ")).ticker == "BRK-B"
    assert db[-1] == (usa_industry._INDUSTRY_SQL, "BRK-B")


@pytest.mark.parametrize("ticker", ["ZZZZ", "", "  ", None, 5])
def test_unknown_ticker_raises(db, ticker):
    with pytest.raises(ValueError, match=r"^no company in filings.sec_companies or filings.filings has the ticker "):
        asyncio.run(usa_industry.usa_industry(ticker))
    assert [sql for sql, *_ in db] == [usa_industry._SEC_TICKER_SQL, usa_industry._INDUSTRY_SQL]


def test_industries(db):
    got = asyncio.run(usa_industry.usa_industries())
    assert [(r.sic_code, r.companies) for r in got] == [("100", None)]
    assert db == [(usa_industry._INDUSTRIES_SQL,)]


def test_synthetic_mode_serves_made_up_companies_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(usa_industry, "_read", usa_industry._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks"))
    importlib.import_module("_synthetic_usa_industry").use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    assert sum(r.companies or 0 for r in asyncio.run(usa_industry.usa_industries())) == 6  # PFBC has no SIC code
    assert asyncio.run(usa_industry.usa_industry("AAPL")).note is None
    assert "ZZNEW" in (asyncio.run(usa_industry.usa_industry("ZZOLD")).note or "")
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(symbol_changes.symbol_changes())  # a read that the helper does not replace must not reach prod
