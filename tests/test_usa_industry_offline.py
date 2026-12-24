"""usa_industry() and usa_industries(): the ticker key, the lookup order (the tickers of filings.sec_companies, then the
latest filing), the unknown ticker, the note when filings.sec_companies has no row for the CIK, with the database
faked."""
import asyncio

import pytest

from arora_data import usa_industry

# SEC labels of 2026-12-06 (AAPL: CIK 0000320193, SIC 3571). AAPL is loaded and BRK-B is not.
AAPL = {"ticker": "AAPL", "cik": "0000320193", "name": "Apple Inc.", "sic_code": "3571",
        "industry_title": "ELECTRONIC COMPUTERS", "office": "Office of Technology", "loaded": True}
BRK = {"ticker": "BRK-B", "cik": "0001067983", "name": None, "sic_code": None, "industry_title": None, "office": None,
       "loaded": False}
# The tickers of filings.sec_companies (2026-12-11). PFBC has no filing; SEC gives no SIC code. The made-up AAPL row has
# another CIK than the AAPL filings, so a test sees which table gave the result.
PFBC = {"ticker": "PFBC", "cik": "0001492165", "name": "Preferred Bank", "sic_code": None, "industry_title": None,
        "office": None, "loaded": True}
AAPL_SEC = {**AAPL, "cik": "0009999999"}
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
            return [dict(r) for r in (AAPL, BRK) if r["ticker"] == args[0]]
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
