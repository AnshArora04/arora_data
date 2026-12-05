"""filings() and filings_series(): the ticker and form lookup, the date filter and the end default, with the database
faked."""
import asyncio
import re
from datetime import date

import pytest

from arora_data import filings

# The tickers and forms are prod labels of 2026-12-05. The filings are made up.
TODAY = date(2026, 12, 5)
D1, D2, D3 = date(2026, 1, 5), date(2026, 2, 2), date(2026, 3, 2)
TICKERS = ["AAPL", "BRK-B", "MSFT"]
FORMS = ["10-K", "10-Q", "13F", "4", "8-K"]


def filing(ticker, form, filed, number):
    return {"ticker": ticker, "cik": "0000320193", "form": form, "filed_date": filed, "period_of_report": None,
            "accession_number": number, "url": f"https://www.sec.gov/Archives/edgar/data/{number}.htm"}


STORED = [filing("AAPL", "10-K", D1, "0001"), filing("AAPL", "4", D2, "0002"), filing("AAPL", "10-K", D3, "0003"),
          filing("BRK-B", "8-K", D2, "0004")]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def tickers():
        reads.append("tickers")
        return list(TICKERS)

    async def has_ticker(ticker):
        reads.append(("ticker", ticker))
        return ticker in TICKERS

    async def forms():
        reads.append("forms")
        return list(FORMS)

    async def stored(ticker, start, end, form):
        reads.append((ticker, start, end, form))
        return [dict(f) for f in STORED if f["ticker"] == ticker and start <= f["filed_date"] <= end
                and form in (None, f["form"])]

    monkeypatch.setattr(filings, "_tickers", tickers)
    monkeypatch.setattr(filings, "_has_ticker", has_ticker)
    monkeypatch.setattr(filings, "_forms", forms)
    monkeypatch.setattr(filings, "_filings", stored)
    monkeypatch.setattr(filings, "today_et", lambda: TODAY)
    return reads


def run(ticker, start=D1, end=D3, form=None):
    return asyncio.run(filings.filings(ticker, start, end, form))


def test_a_ticker_gives_its_filings_from_start_to_end(db):
    assert [(f.ticker, f.form, f.filed_date, f.accession_number) for f in run("AAPL", D2, D3)] == [
        ("AAPL", "4", D2, "0002"), ("AAPL", "10-K", D3, "0003")]
    assert db == [("ticker", "AAPL"), ("AAPL", D2, D3, None)]


def test_a_ticker_in_any_case_and_spacing_and_with_a_dot_is_the_stored_ticker(db):
    assert run(" brk.b ") == run("BRK-B") != []
    assert db[-1] == ("BRK-B", D1, D3, None)


def test_a_form_in_any_case_keeps_only_that_form(db):
    assert [f.accession_number for f in run("AAPL", form=" 10-k")] == ["0001", "0003"]
    assert db == [("ticker", "AAPL"), "forms", ("AAPL", D1, D3, "10-K")]


@pytest.mark.parametrize("bad", ["AAP", "BRK B", "", None, 5])
def test_an_unknown_ticker_raises_before_any_read_of_filings(db, bad):
    with pytest.raises(ValueError, match=re.escape("is not a stored ticker: use a ticker from filings_series(), "
                                                   "such as AAPL")):
        run(bad)
    assert db == ([] if not isinstance(bad, str) else [("ticker", " ".join(bad.split()).upper())])


@pytest.mark.parametrize("bad", ["10K", "S-1", "", 4])
def test_an_unknown_form_raises_before_any_read_of_filings(db, bad):
    with pytest.raises(ValueError, match=f"^{re.escape(repr(bad))} is not a stored form: use one of "
                                         "10-K, 10-Q, 13F, 4, 8-K$"):
        run("AAPL", form=bad)
    assert db == [("ticker", "AAPL"), "forms"]


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        run("AAPL", D3, D1)
    assert db == []


def test_the_end_defaults_to_today_eastern(db):
    asyncio.run(filings.filings("AAPL", D1))
    assert db[-1] == ("AAPL", D1, TODAY, None)


def test_filings_series_is_the_stored_tickers(db):
    assert asyncio.run(filings.filings_series()) == TICKERS
    assert db == ["tickers"]
