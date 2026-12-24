"""usa_institutional_holdings() and usa_institutional_holdings_series(): the filer and ticker lookup, the latest quarter on or
before a date and its default, with the database faked."""
import asyncio
import re
from datetime import date
from decimal import Decimal

import pytest

from arora_data import ownership

# The CIK and the tickers are prod labels of 2026-12-06. The quarters and the positions are made up.
TODAY = date(2026, 12, 6)
Q1, Q2 = date(2026, 6, 30), date(2026, 9, 30)
BERKSHIRE = "0001067983"
QUARTERS = {BERKSHIRE: [Q1, Q2]}
TICKERS = {"AAPL", "KO"}


def row(symbol, value, on):
    return {"cik": BERKSHIRE, "filer_name": "BERKSHIRE HATHAWAY INC", "date": on, "security_cusip": "037833100",
            "symbol": symbol, "name_of_issuer": "APPLE INC", "title_of_class": "COM", "shares": 100, "share_type": "SH",
            "put_call_share": None, "value": Decimal(value)}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if sql == ownership._FILER_REPORT_SQL:
            dates = QUARTERS.get(args[0])
            return [{"found": dates is not None, "report_date": max((d for d in dates or () if d <= args[1]), default=None)}]
        if sql == ownership._TICKER_REPORT_SQL:
            return [{"found": args[0] in TICKERS, "report_date": max((d for d in (Q1, Q2) if d <= args[1]), default=None)}]
        if sql in (ownership._FILER_HOLDINGS_SQL, ownership._TICKER_HOLDINGS_SQL):
            return [row("AAPL", "75901188420.00", args[1]), row("KO", "34432000000.00", args[1]), row(None, "5", args[1])]
        return [{"cik": BERKSHIRE, "filer_name": "BERKSHIRE HATHAWAY INC", "quarters": 2, "first_date": Q1,
                 "latest_date": Q2}]

    monkeypatch.setattr(ownership, "_read", read)
    monkeypatch.setattr(ownership, "today_et", lambda: TODAY)
    return reads


def test_a_filer_gives_all_its_positions_in_its_latest_quarter_up_to_today(db):
    found = asyncio.run(ownership.usa_institutional_holdings(" 1067983 "))
    assert [(h.cik, h.date, h.symbol) for h in found] == [(BERKSHIRE, Q2, "AAPL"), (BERKSHIRE, Q2, "KO"),
                                                          (BERKSHIRE, Q2, None)]
    assert found[0].value == Decimal("75901188420.00")
    assert db == [(ownership._FILER_REPORT_SQL, BERKSHIRE, TODAY), (ownership._FILER_HOLDINGS_SQL, BERKSHIRE, Q2)]


def test_a_ticker_gives_its_positions_in_the_latest_quarter_on_or_before_the_date(db):
    asyncio.run(ownership.usa_institutional_holdings(ticker=" aapl ", date=date(2026, 9, 29)))
    assert db == [(ownership._TICKER_REPORT_SQL, "AAPL", date(2026, 9, 29)), (ownership._TICKER_HOLDINGS_SQL, "AAPL", Q1)]


def test_a_share_class_with_a_dot_is_read_in_the_dash_form(db):
    with pytest.raises(ValueError, match="^' zz.b ' is not a ticker of a stored SEC 13F report$"):
        asyncio.run(ownership.usa_institutional_holdings(ticker=" zz.b "))
    assert db == [(ownership._TICKER_REPORT_SQL, "ZZ-B", TODAY)]


def test_a_filer_and_a_dotted_ticker_give_the_positions_in_the_dash_form(monkeypatch):
    async def read(sql, *args):
        if sql in (ownership._FILER_REPORT_SQL, ownership._TICKER_REPORT_SQL):
            return [{"found": args[0] in (BERKSHIRE, "ZZ-B"), "report_date": Q2}]
        return [row("ZZ-B", "7", Q2), row("KO", "8", Q2)]

    monkeypatch.setattr(ownership, "_read", read)
    assert [h.symbol for h in asyncio.run(ownership.usa_institutional_holdings(BERKSHIRE, " zz.b "))] == ["ZZ-B"]


def test_a_filer_and_a_ticker_give_the_positions_of_the_filer_in_the_ticker(db):
    found = asyncio.run(ownership.usa_institutional_holdings(BERKSHIRE, "ko", Q1))
    assert [(h.date, h.symbol, h.value) for h in found] == [(Q1, "KO", Decimal("34432000000.00"))]
    assert db == [(ownership._TICKER_REPORT_SQL, "KO", Q1), (ownership._FILER_REPORT_SQL, BERKSHIRE, Q1),
                  (ownership._FILER_HOLDINGS_SQL, BERKSHIRE, Q1)]


def test_no_filer_and_no_ticker_raises_before_any_read(db):
    with pytest.raises(ValueError, match="^give a filer, a ticker or both$"):
        asyncio.run(ownership.usa_institutional_holdings())
    assert db == []


@pytest.mark.parametrize(("kind", "bad", "key"), [
    ("filer", "1067984", "0001067984"), ("filer", "BERKSHIRE", ""), ("filer", " ", ""), ("filer", 1067983, ""),
    ("ticker", "MSFT", "MSFT"), ("ticker", "", ""), ("ticker", 5, "")])
def test_an_unknown_filer_or_ticker_raises_before_any_read_of_positions(db, kind, bad, key):
    with pytest.raises(ValueError, match=f"^{re.escape(repr(bad))} is not a {kind} of a stored SEC 13F report$"):
        asyncio.run(ownership.usa_institutional_holdings(**{kind: bad}))
    sql = ownership._FILER_REPORT_SQL if kind == "filer" else ownership._TICKER_REPORT_SQL
    assert db == ([(sql, key, TODAY)] if key else [])


@pytest.mark.parametrize(("kind", "given", "key"), [("filer", BERKSHIRE, BERKSHIRE), ("ticker", "AAPL", "AAPL")])
def test_a_date_before_the_first_quarter_raises(db, kind, given, key):
    with pytest.raises(ValueError, match=f"^{key} has no SEC 13F report on or before 2026-06-29$"):
        asyncio.run(ownership.usa_institutional_holdings(**{kind: given, "date": date(2026, 6, 29)}))
    assert len(db) == 1


def test_the_series_is_each_filer_with_its_quarters(db):
    assert [f.model_dump() for f in asyncio.run(ownership.usa_institutional_holdings_series())] == [
        {"cik": BERKSHIRE, "filer_name": "BERKSHIRE HATHAWAY INC", "quarters": 2, "first_date": Q1, "latest_date": Q2}]
    assert db == [(ownership._FILERS_SQL,)]


@pytest.mark.parametrize(("sql", "reads"), [
    (ownership._FILERS_SQL, 1), (ownership._FILER_REPORT_SQL, 2), (ownership._TICKER_REPORT_SQL, 2),
    (ownership._FILER_HOLDINGS_SQL, 1), (ownership._TICKER_HOLDINGS_SQL, 1)])
def test_each_read_keeps_the_sec_rows_only(sql, reads):
    assert sql.count("FROM ownership.") == sql.count("source = 'edgar'") == reads
