"""industry() and industries(): the ticker key, the unknown ticker, the note while filings.sec_companies has no row for
the CIK, with the database faked."""
import asyncio

import pytest

from arora_data import industry

# SEC labels of 2026-12-06 (AAPL: CIK 0000320193, SIC 3571). AAPL is loaded and BRK-B is not.
AAPL = {"ticker": "AAPL", "cik": "0000320193", "name": "Apple Inc.", "sic_code": "3571",
        "industry_title": "ELECTRONIC COMPUTERS", "office": "Office of Technology", "loaded": True}
BRK = {"ticker": "BRK-B", "cik": "0001067983", "name": None, "sic_code": None, "industry_title": None, "office": None,
       "loaded": False}
CODES = [{"sic_code": "100", "industry_title": "AGRICULTURAL PRODUCTION-CROPS",
          "office": "Industrial Applications and Services", "companies": None}]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if sql == industry._INDUSTRY_SQL:
            return [dict(r) for r in (AAPL, BRK) if r["ticker"] == args[0]]
        assert sql == industry._INDUSTRIES_SQL
        return CODES

    monkeypatch.setattr(industry, "_read", read)
    return reads


def test_industry_of_a_loaded_company(db):
    got = asyncio.run(industry.industry("AAPL"))
    assert (got.cik, got.sic_code, got.industry_title, got.office, got.note) == (
        "0000320193", "3571", "ELECTRONIC COMPUTERS", "Office of Technology", None)


def test_industry_without_sec_companies_row_gives_a_note_not_an_error(db):
    got = asyncio.run(industry.industry("BRK-B"))
    assert (got.cik, got.sic_code, got.industry_title) == ("0001067983", None, None)
    assert got.note == "the SEC data of CIK 0001067983 (filings.sec_companies) is not loaded yet: no SIC code"


def test_industry_ticker_key(db):
    assert asyncio.run(industry.industry(" brk.b ")).ticker == "BRK-B"
    assert db[-1] == (industry._INDUSTRY_SQL, "BRK-B")


@pytest.mark.parametrize("ticker", ["ZZZZ", "", "  ", None, 5])
def test_unknown_ticker_raises(db, ticker):
    with pytest.raises(ValueError, match="is not a stored ticker"):
        asyncio.run(industry.industry(ticker))


def test_industries(db):
    got = asyncio.run(industry.industries())
    assert [(r.sic_code, r.companies) for r in got] == [("100", None)]
    assert db == [(industry._INDUSTRIES_SQL,)]
