"""usa_company_notes(): the choice of the report, the 12(b) table of its cover page and the errors. The database and the
SEC transport are faked (conftest.py): no test sends a call to SEC or reads prod.

REAL SEC files (tests/fixtures/sec/cover, read on 2026-12-29, byte-identical): the cover page R1.htm of a 10-Q of a
group with a security of a subsidiary (0000092122-26-000069), and of a 10-K from before the tagged covers
(0000021344-19-000014). The other pages are made up."""
import asyncio
import datetime as dt
import warnings
from pathlib import Path

import pytest

from arora_data import _sec, usa_company_notes, usa_industry

FX = Path(__file__).parent / "fixtures" / "sec" / "cover"
GROUP = (FX / "so-0000092122-26-000069-R1.htm").read_bytes()
NO_TABLE = (FX / "ko-0000021344-19-000014-R1.htm").read_bytes()
DAY = dt.date
PERIOD = DAY(2020, 1, 1)


def row(tag, *values, member="", name="x", cell="text"):
    cells = "".join(f'<td class="{cell}">{v}<span></span>\n</td>' for v in values)
    return (f"<tr class=\"re\">\n<td class=\"pl\" valign=\"top\"><a class=\"a\" onclick=\"Show.showAR( this, "
            f"'defref_{tag}{member}', window );\">{name}</a></td>\n{cells}</tr>\n")


def page(*rows):
    return ("<html><table>" + "".join(rows) + "</table></html>").encode()


TITLE, SYMBOL, EXCHANGE = "dei_Security12bTitle", "dei_TradingSymbol", "dei_SecurityExchangeName"
ONE = page(row(TITLE, "Common Stock"), row(SYMBOL, "ZZ"), row(EXCHANGE, "NYSE"))


def report(acc, form, filed, period: dt.date | None = PERIOD, **change):
    return {"ticker": "ZZ-B", "cik": "0000000007", "form": form, "filed_date": filed, "period_of_report": period,
            "accession_number": acc, "is_xbrl": True, **change}


@pytest.fixture
def call(monkeypatch, sec):
    """call(reports, pages, date): the rows. reports go to the faked database, pages to the faked SEC. The company that
    has the ticker now is CIK 7."""
    async def company(ticker):
        if ticker != "zz.b":
            raise ValueError(f"no company has the ticker {ticker!r}")
        return usa_industry.CompanyIndustry(ticker="ZZ-B", cik="0000000007", name="Z", sic_code=None,
                                            industry_title=None, office=None, note=run.note)

    def run(reports, pages, *date, ticker="zz.b"):
        async def rows(sql, name, cik, start, end, forms):
            assert (sql, name, cik) == (usa_company_notes._REPORTS_SQL, "ZZ-B", "0000000007")
            return [dict(r) for r in reports if start <= r["filed_date"] <= end and r["form"] in forms]

        monkeypatch.setattr(usa_industry, "usa_industry", company)
        monkeypatch.setattr(usa_company_notes, "_read", rows)
        for acc, body in pages.items():
            answer = (200, {}, body) if body else (404, {}, b"")
            sec.answers[_sec.archives_url(acc.split("-")[0], acc, "R1.htm")] = [answer]

        async def user():
            return await usa_company_notes.usa_company_notes(ticker, *date)

        return asyncio.run(user())

    run.note = None
    return run


OLD, NEW = "0000000007-25-000001", "0000000007-25-000002"


def test_the_last_report_on_or_before_the_date_gives_the_list(call, sec):
    reports = [report(OLD, "10-K", DAY(2025, 2, 20)), report(NEW, "10-Q", DAY(2025, 5, 1)),
               report("0000000007-25-000003", "10-K/A", DAY(2025, 6, 1))]
    pages = {OLD: page(row(TITLE, "Old Note")), NEW: ONE}
    assert [r.model_dump() for r in call(reports, pages, DAY(2025, 6, 2))] == [{
        "ticker": "ZZ-B", "title": "Common Stock", "symbol": "ZZ", "exchange": "NYSE", "subsidiary": None,
        "form": "10-Q", "filed_date": DAY(2025, 5, 1), "accession_number": NEW}]
    assert [r.accession_number for r in call(reports, pages, DAY(2025, 5, 1))] == [NEW]
    assert [r.title for r in call(reports, pages, DAY(2025, 4, 30))] == ["Old Note"]
    assert len(sec.calls) == 2  # the second read of a report comes from the disk cache


@pytest.mark.parametrize("form", ["10-K", "10-KT", "10-Q", "10-QT", "20-F"])
def test_each_form_of_a_report_counts(call, form):
    assert call([report(NEW, form, DAY(2025, 5, 1))], {NEW: ONE}, DAY(2025, 6, 1))[0].form == form


OTHER = "0000000003-25-000009"  # a report of another CIK under the same ticker


@pytest.mark.parametrize("filed", [DAY(2025, 5, 1), DAY(2025, 5, 20)])
def test_a_report_of_another_cik_never_wins_from_the_company(call, filed):
    reports = [report(OTHER, "10-Q", filed, DAY(2025, 4, 30), cik="0000000003"), report(NEW, "10-Q", DAY(2025, 5, 1))]
    pages = {OTHER: page(row(TITLE, "Stock of another company")), NEW: ONE}
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert [r.accession_number for r in call(reports, pages, DAY(2025, 6, 1))] == [NEW]


def test_a_report_from_before_a_change_of_the_cik_gives_one_warning(call):
    reports = [report(OTHER, "10-K", DAY(2025, 2, 1), cik="0000000003"), report(NEW, "10-Q", DAY(2025, 5, 1))]
    with pytest.warns(UserWarning) as caught:
        got = call(reports, {OTHER: ONE, NEW: ONE}, DAY(2025, 4, 30))
    assert [r.accession_number for r in got] == [OTHER]
    assert [str(w.message) for w in caught] == [
        "the last report of ZZ-B on 2025-04-30 is of CIK 0000000003, and not of CIK 0000000007, which has the ticker "
        "now: the same company before a change of its CIK, or another company"]
    assert caught[0].filename == __file__


def test_the_note_on_an_old_ticker_is_a_warning(call):
    call.note = "ZZ-B can be an old ticker"
    with pytest.warns(UserWarning) as caught:
        call([report(NEW, "10-Q", DAY(2025, 5, 1))], {NEW: ONE}, DAY(2025, 6, 1))
    assert [(str(w.message), w.filename) for w in caught] == [("ZZ-B can be an old ticker", __file__)]


def test_a_page_that_is_no_cover_raises_and_does_not_stay_in_the_cache(call, sec):
    reports = [report(NEW, "10-Q", DAY(2025, 5, 1))]
    with pytest.raises(_sec.SecError, match="not a tagged cover page"):
        call(reports, {NEW: b"<html>try again later</html>"}, DAY(2025, 6, 1))
    assert call(reports, {NEW: ONE}, DAY(2025, 6, 1))[0].title == "Common Stock"
    assert len(sec.calls) == 2


def test_the_default_date_is_today_and_the_newer_period_wins_on_one_day(call, monkeypatch):
    monkeypatch.setattr(usa_company_notes, "today_et", lambda: DAY(2025, 5, 1))
    reports = [report(OLD, "10-K", DAY(2025, 5, 1), None), report(NEW, "10-Q", DAY(2025, 5, 1), DAY(2025, 3, 31)),
               report("0000000007-25-000009", "10-Q", DAY(2025, 5, 2))]
    assert call(reports, {NEW: ONE})[0].accession_number == NEW


def test_a_real_cover_gives_each_security_and_the_subsidiary(call):
    got = call([report(NEW, "10-Q", DAY(2026, 11, 5))], {NEW: GROUP}, DAY(2026, 12, 1))
    assert [(r.symbol, r.subsidiary) for r in got] == [
        ("SO", None), ("SOJC", None), ("SOJD", None), ("SOJE", None), ("SO 81", None), ("SOJF", None),
        ("SOMN", None), ("GPJA", "GEORGIA POWER CO")]
    assert got[0].title == "Common Stock, par value $0.01 per share"
    assert got[7].title == "Series 2017A 5.00% Junior Subordinated Notes due 2077"
    assert {r.exchange for r in got} == {"NYSE"}


def test_the_layouts_of_a_cover():
    note = row("us-gaap_StatementClassOfStockAxis", "&#160;", member="=zz_NoteMember", name="Note [Member]")
    owner = row("dei_LegalEntityAxis", "&#160;", member="=zz_SubMember", name="Sub Co [Member]")
    # The symbol can stand before the title, and a note can have no symbol and no exchange.
    assert usa_company_notes._cover(page(row(SYMBOL, "ZZ"), row(TITLE, "A &amp;  B\nStock"), owner, note,
                                         row(TITLE, "1% Note"))) == [
        {"title": "A & B Stock", "symbol": "ZZ", "exchange": None, "subsidiary": None},
        {"title": "1% Note", "symbol": None, "exchange": None, "subsidiary": None}]
    # Each member can have its own column.
    assert usa_company_notes._cover(page(owner, row(TITLE, "&#160;", "S", "T"), row(SYMBOL, "&#160;", "&#160;", "TT"),
                                         row(EXCHANGE, "&#160;", "NYSE", "NASDAQ"))) == [
        {"title": "S", "symbol": None, "exchange": "NYSE", "subsidiary": "Sub Co"},
        {"title": "T", "symbol": "TT", "exchange": "NASDAQ", "subsidiary": "Sub Co"}]
    # A value can stand in the cell of a number, and the name of a member can have a hyphen.
    assert usa_company_notes._cover(page(
        row(TITLE, "S"), row(SYMBOL, "1", cell="num"),
        row("us-gaap_StatementClassOfStockAxis", "&#160;", member="=zz-a_B.CMember"),
        row(TITLE, "T"), row(SYMBOL, "2", cell="nump"))) == [
        {"title": t, "symbol": s, "exchange": None, "subsidiary": None} for t, s in (("S", "1"), ("T", "2"))]


@pytest.mark.parametrize(("change", "body"), [({}, NO_TABLE), ({}, None), ({"is_xbrl": False}, ONE)])
def test_a_report_with_no_tagged_table_raises_and_is_never_an_empty_list(call, sec, change, body):
    with pytest.raises(ValueError, match=rf"10-K, filed 2025-02-20, {OLD}\) has no tagged list"):
        call([report(OLD, "10-K", DAY(2025, 2, 20), **change)], {OLD: body}, DAY(2025, 3, 1))
    assert len(sec.calls) == (not change)  # the table filings.filings already shows a report with no tagged data


def test_no_report_and_an_unknown_ticker_raise(call, sec):
    with pytest.raises(ValueError, match="ZZ-B has no 10-K, 10-Q or 20-F filed from 2019-01-01 to 2025-01-01"):
        call([report(OLD, "10-K", DAY(2018, 12, 31)), report(NEW, "10-K", DAY(2025, 1, 2))], {}, DAY(2025, 1, 1))
    with pytest.raises(ValueError, match="no company has the ticker 'NOPE'"):
        call([], {}, ticker="NOPE")
    assert sec.calls == []


def test_an_old_report_gives_one_warning(call):
    reports = [report(OLD, "20-F", DAY(2024, 1, 1))]
    with pytest.warns(UserWarning) as caught:
        call(reports, {OLD: ONE}, DAY(2025, 2, 5))  # 401 days
    assert [str(w.message) for w in caught] == ["the last report of ZZ-B on 2025-02-05 is a 20-F filed 2024-01-01"]
    assert caught[0].filename == __file__
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        call(reports, {}, DAY(2025, 2, 4))


def test_a_refusal_of_sec_is_not_a_missing_cover(call, sec):
    sec.answers[_sec.archives_url("7", OLD, "R1.htm")] = [(403, {}, b"")]
    with pytest.raises(_sec.SecBlocked):
        call([report(OLD, "10-K", DAY(2025, 2, 20))], {}, DAY(2025, 3, 1))
