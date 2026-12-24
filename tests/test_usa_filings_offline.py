"""usa_filings() and usa_filings_series(): the ticker and form lookup, the date filter and the end default, with the database
faked."""
import asyncio
import re
from datetime import UTC, date, datetime

import pytest

from arora_data import _db, _readers, usa_filings
from arora_data.dates import EASTERN

# The tickers and forms are prod labels of 2026-12-05. The filings are made up.
TODAY = date(2026, 12, 5)
D1, D2, D3 = date(2026, 1, 5), date(2026, 2, 2), date(2026, 3, 2)
TICKERS = ["AAPL", "BRK-B", "MSFT"]
FORMS = ["10-K", "10-Q", "13F", "4", "8-K"]
# The forms after FIL-ADD PR-B (main repo): the legacy "13F" stays on the older rows, the new rows have the SEC form.
FORMS_PRB = ["10-K", "10-K/A", "10-Q", "13F", "13F-HR", "13F-HR/A", "13F-NT", "13FCONP", "20-F", "4", "4/A", "8-K"]
# The forms on 2026-12-10, after the FIL-ADD backfill and migration 147: no row has the legacy "13F".
FORMS_NOW = ["10-K", "10-K/A", "10-K405", "10-Q", "13F-E", "13F-HR", "13F-HR/A", "13F-NT", "13FCONP", "20-F", "4",
             "6-K", "8-K", "8-K/A"]
# 23:15 UTC is 18:15 ET on the day before the filing date: the SEC accepted it after its cut-off.
LATE = datetime(2026, 1, 2, 23, 15, tzinfo=UTC)


def filing(ticker, form, filed, number, accepted: datetime | None = LATE):
    return {"ticker": ticker, "cik": "0000320193", "form": form, "filed_date": filed, "period_of_report": None,
            "accession_number": number, "url": f"https://www.sec.gov/Archives/edgar/data/{number}.htm",
            "items": ["2.02", "9.01"] if form == "8-K" else None, "acceptance_datetime": accepted, "is_xbrl": True,
            "size_bytes": 12345}


STORED = [filing("AAPL", "10-K", D1, "0001"), filing("AAPL", "4", D2, "0002"), filing("AAPL", "10-K", D3, "0003"),
          filing("BRK-B", "8-K", D2, "0004", accepted=None), filing("BRK-B", "13F", D1, "0005"), filing("BRK-B", "13F-HR", D2, "0006"),
          filing("BRK-B", "13F-HR/A", D3, "0007"), filing("BRK-B", "10-K/A", D3, "0008")]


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

    async def stored(ticker, start, end, forms):
        reads.append((ticker, start, end, forms))
        return [dict(f) for f in STORED if f["ticker"] == ticker and start <= f["filed_date"] <= end
                and (forms is None or f["form"] in forms)]

    monkeypatch.setattr(usa_filings, "_tickers", tickers)
    monkeypatch.setattr(usa_filings, "_has_ticker", has_ticker)
    monkeypatch.setattr(usa_filings, "_forms", forms)
    monkeypatch.setattr(usa_filings, "_filings", stored)
    monkeypatch.setattr(usa_filings, "today_et", lambda: TODAY)
    return reads


def run(ticker, start=D1, end=D3, form=None):
    return asyncio.run(usa_filings.usa_filings(ticker, start, end, form))


def test_a_ticker_gives_its_filings_from_start_to_end(db):
    assert [(f.ticker, f.form, f.filed_date, f.accession_number) for f in run("AAPL", D2, D3)] == [
        ("AAPL", "4", D2, "0002"), ("AAPL", "10-K", D3, "0003")]
    assert db == [("ticker", "AAPL"), ("AAPL", D2, D3, None)]


def test_a_ticker_in_any_case_and_spacing_and_with_a_dot_is_the_stored_ticker(db):
    assert run(" brk.b ") == run("BRK-B") != []
    assert db[-1] == ("BRK-B", D1, D3, None)


def test_a_form_in_any_case_keeps_only_that_form(db):
    assert [f.accession_number for f in run("AAPL", form=" 10-k")] == ["0001", "0003"]
    assert db == [("ticker", "AAPL"), "forms", ("AAPL", D1, D3, ["10-K"])]


def test_13f_keeps_each_13f_form_and_the_other_forms_stay_exact(db, monkeypatch):
    assert [f.accession_number for f in run("BRK-B", form="13f")] == ["0005"]  # the forms of 2026-12-05
    assert db[-1] == ("BRK-B", D1, D3, ["13F"])

    async def forms_prb():
        return list(FORMS_PRB)

    monkeypatch.setattr(usa_filings, "_forms", forms_prb)
    assert [f.accession_number for f in run("BRK-B", form=" 13F")] == ["0005", "0006", "0007"]
    assert db[-1] == ("BRK-B", D1, D3, ["13F", "13F-HR", "13F-HR/A", "13F-NT", "13FCONP"])
    assert [f.accession_number for f in run("BRK-B", form="13f-hr")] == ["0006"]
    assert [f.accession_number for f in run("BRK-B", form="10-K")] == []  # "10-K" does not give "10-K/A"
    assert [f.accession_number for f in run("BRK-B", form="10-k/a")] == ["0008"]

    async def forms_now():
        return list(FORMS_NOW)

    monkeypatch.setattr(usa_filings, "_forms", forms_now)  # no "13F" form is stored: the alias still gives the 13F forms
    assert [f.accession_number for f in run("BRK-B", form="13F")] == ["0006", "0007"]
    assert db[-1] == ("BRK-B", D1, D3, ["13F-E", "13F-HR", "13F-HR/A", "13F-NT", "13FCONP"])


def test_the_acceptance_time_is_in_us_eastern_and_the_new_fields_are_the_tables(db):
    aapl = run("AAPL")[0]
    at = aapl.acceptance_datetime
    assert at is not None and at == LATE and at.tzinfo == EASTERN
    assert str(aapl.acceptance_datetime) == "2026-01-02 18:15:00-05:00"  # not the filing date: filed_date is D1
    assert (aapl.items, aapl.is_xbrl, aapl.size_bytes) == (None, True, 12345)
    brk = run("BRK-B", form="8-k")[0]
    assert (brk.items, brk.acceptance_datetime) == (["2.02", "9.01"], None)


@pytest.mark.parametrize("bad", ["AAP", "BRK B", "", None, 5])
def test_an_unknown_ticker_raises_before_any_read_of_filings(db, bad):
    with pytest.raises(ValueError, match=re.escape("is not a stored ticker: use a ticker from usa_filings_series(), "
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
    asyncio.run(usa_filings.usa_filings("AAPL", D1))
    assert db[-1] == ("AAPL", D1, TODAY, None)


def test_the_tickers_are_read_in_parts_at_the_same_time_and_come_once_in_order(monkeypatch):
    stored = ["0AA", "A", "CNO", "CNOB", "CNOBA", "GYRE", "MM", "NECB", "SITE", "SITM", "ZZZZ"]  # each bound, and its neighbors
    parts = []

    async def read(sql, first, end):
        assert sql == usa_filings._TICKERS_SQL
        parts.append(first)
        await asyncio.sleep(0)
        assert len(parts) == _db.POOL_SIZE  # each part starts before the first one ends
        return [{"ticker": t} for t in stored if first <= t and (end is None or t < end)]

    monkeypatch.setattr(_readers, "_read", read)
    assert asyncio.run(usa_filings.usa_filings_series()) == stored


def test_a_ticker_added_between_the_parts_repeats_or_loses_no_ticker(monkeypatch):
    stored, reads = ["A", "CNOB", "GYRE", "NECB", "SITM"], []

    async def read(sql, first, end):
        got = [{"ticker": t} for t in sorted(stored) if first <= t and (end is None or t < end)]
        reads.append(first)
        stored.extend([f"B{len(reads)}", f"T{len(reads)}"])  # other rows arrive after each part
        return got

    monkeypatch.setattr(_readers, "_read", read)
    got = asyncio.run(usa_filings.usa_filings_series())
    assert got == sorted(set(got)) and {"A", "CNOB", "GYRE", "NECB", "SITM"} <= set(got) <= set(stored)
    assert "T1" in got and "B1" not in got  # the last part sees the new rows, the first part does not


def test_a_part_stops_its_scan_at_its_end():
    # With no stop in the step, each part reads all the later tickers too: the same rows, but up to 5 times the pages.
    assert "WHERE $2::text IS NULL OR t.ticker < $2)" in usa_filings._TICKERS_SQL


def test_filings_series_is_the_stored_tickers(db):
    assert asyncio.run(usa_filings.usa_filings_series()) == TICKERS
    assert db == ["tickers"]
