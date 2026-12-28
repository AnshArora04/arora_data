"""usa_current_reports(): the index (filings.filings, forms 8-K and 8-K/A), one row for each item and each EX-99 exhibit,
and the rules E1-E5 of reports/functions_onDemand_2026-12-18/PLAN.md, section 3. The database and the SEC transport
are faked (conftest.py): no test sends a call to SEC or reads prod.

REAL SEC files (tests/fixtures/sec/8k): the main document, the EX-99.1 (Coverage, 2026-12-18 04:31 ET, byte-identical)
and the filing header (2026-12-26 04:38 ET, byte-identical) of the AAPL 8-K 0000320193-26-000024, and the filing header
of the BRC 8-K 0001213900-26-125525 (FIL-ADD P0, 2026-12-06)."""
import asyncio
import datetime as dt
import re
import time
import warnings
from pathlib import Path

import pytest

from arora_data import _sec, current, usa_filings, usa_industry, sync
from arora_data.frames import to_df

FX = Path(__file__).parent / "fixtures" / "sec" / "8k"
ACC = "0000320193-26-000024"
FOLDER = "https://www.sec.gov/Archives/edgar/data/320193/000032019326000024"
MAIN, EX99, HDR = (f"{FOLDER}/aapl-20261102.htm", f"{FOLDER}/a8-kex991q4202609262026.htm",
                   f"{FOLDER}/{ACC}-index-headers.html")
STORED = "https://www.sec.gov/Archives/edgar/data/0000320193/000032019326000024/aapl-20261102.htm"
START, END = dt.date(2026, 11, 1), dt.date(2026, 11, 30)


HEADER = (FX / f"{ACC}-index-headers.html").read_bytes()
TEXT = (FX / "aapl-20261102.htm").read_bytes()


def _row(**change: object) -> dict:
    return {"ticker": "AAPL", "cik": "0000320193", "form": "8-K", "filed_date": dt.date(2026, 11, 2),
            "period_of_report": dt.date(2026, 11, 2), "accession_number": ACC, "url": STORED,
            "items": ["2.02", "9.01"], "acceptance_datetime": None, "is_xbrl": True, "size_bytes": 420455, **change}


@pytest.fixture
def db(monkeypatch, sec):
    """AAPL: one stored 8-K, the Q4 results of 2026-11-02."""
    reads: list[tuple] = []
    stored = [_row()]

    async def company(ticker):
        reads.append(("industry", ticker))
        if ticker.strip().upper() != "AAPL":
            raise ValueError(f"no company in filings.sec_companies or filings.filings has the ticker {ticker!r}")
        return usa_industry.CompanyIndustry(ticker="AAPL", cik="0000320193", name="Apple Inc.", sic_code="3571",
                                        industry_title=None, office=None, note=None)

    async def rows(ticker, start, end, forms):
        reads.append(("filings", ticker, start, end, forms))
        return [dict(r) for r in stored if r["ticker"] == ticker and start <= r["filed_date"] <= end
                and r["form"] in forms]

    monkeypatch.setattr(usa_industry, "usa_industry", company)
    monkeypatch.setattr(usa_filings, "_filings", rows)
    sec.answers[MAIN] = [(200, {}, TEXT)]
    sec.answers[HDR] = [(200, {}, HEADER)]
    sec.answers[EX99] = [(200, {}, (FX / "a8-kex991q4202609262026.htm").read_bytes())]
    monkeypatch.setattr(current, "today_et", lambda: dt.date(2026, 12, 18))
    return reads, stored


def reports(ticker="AAPL", start=START, end=END, **kw):
    return asyncio.run(current.usa_current_reports(ticker, start, end, **kw))


def test_an_8k_gives_one_row_for_each_item_then_each_ex_99(db, sec):
    rows = reports()
    assert [c[0] for c in sec.calls] == [MAIN, HDR, EX99]  # no zero-padded CIK: that is a 301 at SEC (T3)
    assert [(r.part, r.code, r.title) for r in rows] == [
        ("item", "2.02", "Results of Operations and Financial Condition."),
        ("item", "9.01", "Financial Statements and Exhibits."),
        ("exhibit", "EX-99.1", "EX-99.1")]
    assert {(r.ticker, r.accession_number, r.form, r.filed_date) for r in rows} == {
        ("AAPL", ACC, "8-K", dt.date(2026, 11, 2))}
    assert rows[0].text.startswith("On November 2, 2026, Apple Inc. (“Apple”) issued a press release")
    assert rows[0].text.endswith("except as shall be expressly set forth by specific reference in such a filing.")
    assert rows[1].text.startswith("(d)Exhibits.\nExhibit\nNumber\nExhibit Description\n99.1\n")
    assert rows[1].text.endswith("Inline XBRL for the cover page of this Current Report on Form 8-K.")  # no signature
    assert rows[2].text.startswith("Exhibit 99.1\nApple reports fourth quarter results\n")
    assert [r.chars for r in rows] == [len(r.text) for r in rows] == [590, 179, 11_005]
    assert db[0] == [("industry", "AAPL"), ("filings", "AAPL", START, END, ["8-K", "8-K/A"])]


def test_a_second_call_sends_no_sec_call(db, sec):
    assert reports() == reports()
    assert len(sec.calls) == 3


def test_exhibits_false_gives_the_items_with_one_call(db, sec):
    assert [r.code for r in reports(exhibits=False)] == ["2.02", "9.01"]
    assert [c[0] for c in sec.calls] == [MAIN]


def test_the_items_filter_reads_filings_filings_only(db, sec):
    assert len(reports(items=[" 2.02"])) == 3
    assert reports(items=["5.02", "7.01"]) == []
    assert [c[0] for c in sec.calls] == [MAIN, HDR, EX99]  # the second call sent none


@pytest.mark.parametrize("bad", ["2.02", [], ["2.2"], ["Item 2.02"], [2.02]])
def test_a_bad_items_value_raises(db, bad):
    with pytest.raises(ValueError, match="items"):
        reports(items=bad)


def test_an_unknown_ticker_and_bad_dates_raise(db):
    with pytest.raises(ValueError, match="ZZZZ9"):
        reports("ZZZZ9")
    with pytest.raises(ValueError):
        reports(start=END, end=START)


def test_the_end_defaults_to_today(db):
    asyncio.run(current.usa_current_reports("AAPL", START, exhibits=False))
    assert db[0][-1] == ("filings", "AAPL", START, dt.date(2026, 12, 18), ["8-K", "8-K/A"])


def test_e1_html_to_text():
    page = (b"<html><head><style>p {color: red}</style><script>var x = 1;</script></head><body>"
            b"<ix:header><ix:hidden>0000320193</ix:hidden></ix:header>"
            b"<p>One&#160;&#160;  two<br>three</p><table><tr><td>a</td><td>b</td></tr></table>"
            b"<ul><li>c</li><li>d</li></ul></body></html>")
    assert current._text(page, "x.htm", ACC) == "One two\nthree\na\nb\nc\nd"


def test_e1_the_real_documents_have_no_hidden_xbrl_and_keep_their_text():
    main = current._text(TEXT, "aapl-20261102.htm", ACC)
    assert len(main) == 3_482 and "0000320193" not in main  # the ix:header block holds the CIK 9 times
    assert main.count("\n") == 85


def test_e1_a_text_document_is_not_html_and_windows_text_is_read():
    assert current._text(b"Item 1.01 <b>x</b>\r\n\r\n  a  \x92b", "x.txt", ACC) == "Item 1.01 <b>x</b>\na ’b"


def test_e1_an_open_tag_that_hides_the_rest_raises_and_is_not_cached(db, sec):
    sec.answers[MAIN] = [(200, {}, b"<title>Form 8-K<body><p>Item 2.02 Results</p>"), (200, {}, TEXT)]
    with pytest.raises(ValueError, match=f"E1 {ACC}: aapl-20261102.htm has an open title, style, script or ix:header"):
        reports(exhibits=False)
    assert _sec.sec_cache_info().files == 0
    assert [r.code for r in reports(exhibits=False)] == ["2.02", "9.01"]  # fetched again
    assert [c[0] for c in sec.calls] == [MAIN, MAIN]


def test_e1_a_document_that_is_not_text_raises_and_is_not_cached(db, sec):
    sec.answers[MAIN] = [(200, {}, b"\x81")]
    with pytest.raises(ValueError, match=f"E1 {ACC}: aapl-20261102.htm is not UTF-8 or Windows text"):
        reports()
    assert _sec.sec_cache_info().files == 0


def test_e1_an_exhibit_that_is_not_html_or_text_raises_before_its_call(db, sec):
    sec.answers[HDR] = [(200, {}, HEADER.replace(b"a8-kex991q4202609262026.htm", b"press.pdf"))]
    with pytest.raises(ValueError, match=f"E1 {ACC}: press.pdf is not HTML or text"):
        reports()
    assert [c[0] for c in sec.calls] == [MAIN, HDR]


@pytest.mark.parametrize("items,headings", [(["2.02", "9.01", "7.01"], ["2.02", "9.01"]),
                                            (["2.02"], ["2.02", "9.01"]),
                                            (None, ["2.02", "9.01"]),
                                            (["2.02", "9.01"], ["2.02", "9.01", "2.02"])])
def test_e2_headings_that_are_not_the_items_give_one_row_with_the_full_text_and_a_warning(db, sec, items, headings):
    db[1][0] = _row(items=items)
    if headings.count("2.02") == 2:  # a repeated heading: the same codes, but the split is not sure
        sec.answers[MAIN] = [(200, {}, TEXT.replace(b"</body>", b"<p>Item 2.02 again</p></body>"))]
    warning = f"E2 {ACC}: the item headings {headings} are not the items {items}"
    with pytest.warns(UserWarning, match=re.escape(warning)):
        rows = reports(exhibits=False)
    assert [(r.code, r.title) for r in rows] == [(None, None)]
    assert "Kevan Parekh\nSenior Vice President,\nChief Financial Officer" in rows[0].text  # the signature too
    assert rows[0].text.startswith("UNITED STATES\nSECURITIES AND EXCHANGE COMMISSION\n")  # also the cover page


def test_e2_no_heading_and_no_item_gives_one_row_with_no_warning(db, sec):
    db[1][0] = _row(items=None)
    sec.answers[MAIN] = [(200, {}, b"<p>No items here.</p>")]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert [(r.code, r.text) for r in reports(exhibits=False)] == [(None, "No items here.")]


def test_e3_the_exhibit_type_comes_from_the_header_of_a_real_filing():
    real = (FX / "0001213900-26-125525-index-headers.html").read_bytes()
    assert current._exhibits(real, "0001213900-26-125525") == [
        ("EX-99.1", "ea031382401ex99-1.htm", "SANGOMA SEDAR+ FILING SUBMITTED DECEMBER 1, 2026, CONTAINING UNAUDITED "
         "PRO FORMA CONDENSED COMBINED FINANCIAL INFORMATION FOR THE NINE MONTHS ENDED SEPTEMBER 30, 2026 AND FOR THE "
         "YEAR ENDED DECEMBER 31, 2025, AND RELATED NOTES"),
        ("EX-99.2", "ea031382401ex99-2.htm", "PRESS RELEASE, DATED DECEMBER 1, 2026, ISSUED BY BRC")]


def test_e3_an_ex_95_gives_no_row(db, sec):
    sec.answers[HDR] = [(200, {}, HEADER.replace(b"EX-101.SCH", b"EX-95").replace(b"aapl-20261102.xsd", b"ex95.htm"))]
    assert [r.code for r in reports() if r.part == "exhibit"] == ["EX-99.1"]


def test_e3_an_exhibit_named_like_another_type_keeps_its_header_type(db, sec):
    sec.answers[HDR] = [(200, {}, HEADER.replace(b"a8-kex991q4202609262026.htm", b"press.htm")
                         .replace(b"aapl-20261102.xsd", b"ex99-2.xsd"))]
    sec.answers[f"{FOLDER}/press.htm"] = [(200, {}, b"<p>Press release</p>")]
    assert [(r.code, r.text) for r in reports() if r.part == "exhibit"] == [("EX-99.1", "Press release")]


def test_e3_no_header_at_sec_gives_the_items_and_a_warning_with_the_accession(db, sec):
    # SEC has no header page for some old 8-Ks (AAPL 2008 and 2010, Coverage of 2026-12-20).
    sec.answers[HDR] = [(404, {}, b"")]
    with pytest.warns(UserWarning, match=f"^E3 {ACC}: SEC has no filing header .* no exhibit rows for this filing"):
        rows = reports()
    assert [(r.part, r.code) for r in rows] == [("item", "2.02"), ("item", "9.01")]
    assert [c[0] for c in sec.calls] == [MAIN, HDR]  # no exhibit call


def test_a_paper_filing_gives_no_row_and_a_warning_with_the_accession(db, sec):
    paper = "9999999997-02-037872"  # the form of JPM's paper 10-K/A filings: no document at SEC
    db[1].append(_row(accession_number=paper, filed_date=dt.date(2026, 11, 5), url=(
        f"https://www.sec.gov/Archives/edgar/data/0000320193/{paper.replace('-', '')}/{paper}.paper")))
    with pytest.warns(UserWarning, match=f"^1 paper filings have no document at SEC, thus no row: {paper}$"):
        rows = reports()
    assert {r.accession_number for r in rows} == {ACC}
    assert [c[0] for c in sec.calls] == [MAIN, HDR, EX99]


def _add_other_cik(db, sec):
    """A made-up 8-K of another CIK under the same ticker, with other item codes."""
    acc, folder = "0000000042-26-000001", "https://www.sec.gov/Archives/edgar/data/42/000000004226000001"
    db[1].append(_row(cik="0000000042", accession_number=acc, filed_date=dt.date(2026, 11, 5), items=["5.02"],
                      url=f"{folder}/other.htm"))
    sec.answers[f"{folder}/other.htm"] = [(200, {}, b"<p>Item 5.02 New director</p><p>Text.</p>")]
    return acc


def test_filings_of_2_ciks_give_all_rows_and_one_warning_with_the_ciks(db, sec):
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # 1 CIK: no warning
        one = reports(exhibits=False)
    acc = _add_other_cik(db, sec)
    with pytest.warns(UserWarning) as got:
        rows = reports(exhibits=False)
    assert [str(w.message) for w in got] == [
        "the filings of AAPL have 2 CIKs (0000000042, 0000320193): one company with a new CIK, or different companies; "
        "usa_filings() gives the CIK of each accession number"]
    assert rows[:2] == one and [(r.accession_number, r.code, r.text) for r in rows[2:]] == [(acc, "5.02", "Text.")]


def test_an_items_filter_that_leaves_one_cik_gives_no_warning(db, sec):
    _add_other_cik(db, sec)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert {r.accession_number for r in reports(items=["2.02"], exhibits=False)} == {ACC}


def test_e3_a_header_with_no_document_raises_and_is_not_cached(db, sec):
    sec.answers[HDR] = [(200, {}, b"<HTML><BODY>Access denied</BODY></HTML>")]
    with pytest.raises(ValueError, match=f"E3 {ACC}: the filing header lists no document"):
        reports()
    assert not _sec._cache_path(HDR, None).exists()


def test_e4_old_codes_stay_as_filed(db, sec):
    db[1][0] = _row(items=["12", "7"], filed_date=dt.date(2004, 7, 1), url=STORED)
    sec.answers[MAIN] = [(200, {}, TEXT.replace(b"Item 2.02", b"Item 12.").replace(b"Item 9.01", b"Item 7."))]
    rows = asyncio.run(current.usa_current_reports("AAPL", dt.date(2004, 1, 1), END, exhibits=False))
    assert [(r.code, r.title) for r in rows] == [("12", "Results of Operations and Financial Condition."),
                                                 ("7", "Financial Statements and Exhibits.")]


def test_e5_a_row_that_links_to_the_folder_reads_the_full_submission_text(db, sec):
    db[1][0] = _row(url="https://www.sec.gov/Archives/edgar/data/0000320193/000032019326000024/")
    sec.answers[f"{FOLDER}/{ACC}.txt"] = [(200, {}, b"<SEC-DOCUMENT>\nITEM 2.02. RESULTS\n<b>a</b>\nItem 9.01 x\nb\n"
                                                    b"SIGNATURES\nc\n")]
    assert [(r.code, r.title, r.text) for r in reports(exhibits=False)] == [("2.02", "RESULTS", "<b>a</b>"),
                                                                           ("9.01", "x", "b")]


# HAND-MADE in the form of the full submission texts of 1994 to 2000: the SEC header, the 8-K, then an exhibit.
_8K = b"<DOCUMENT>\n<TYPE>8-K\n<SEQUENCE>1\n<TEXT>\nFORM 8-K\nItem 5. Other Events\nnews\nItem 7. Exhibits\nlist\n"
_EXHIBIT = b"</TEXT>\n</DOCUMENT>\n<DOCUMENT>\n<TYPE>EX-3\n<SEQUENCE>2\n<TEXT>\nBY-LAWS\nSIGNATURES\n</TEXT>\n"


@pytest.mark.parametrize("header", [
    b"-----BEGIN PRIVACY-ENHANCED MESSAGE-----\nMIC-Info: x\n\n<SEC-DOCUMENT>a.txt\n<SEC-HEADER>\nFILER:\n",
    b"<SEC-DOCUMENT>a.txt : 19990101\n<SEC-HEADER>\nFILER:\n</SEC-HEADER>\n",
    b"<IMS-DOCUMENT>a.txt : 19950101\n<IMS-HEADER>\nFILER:\n</IMS-HEADER>\n",
    b"<SEC-HEADER>\nFILER:\n</SEC-HEADER>\n", b""])
def test_e1_a_full_submission_text_gives_no_sec_header_and_no_attached_document(db, sec, header):
    db[1][0] = _row(items=["5", "7"], url="https://www.sec.gov/Archives/edgar/data/0000320193/000032019326000024/")
    sec.answers[f"{FOLDER}/{ACC}.txt"] = [(200, {}, header + _8K + _EXHIBIT)]
    assert [(r.code, r.text) for r in reports(exhibits=False)] == [("5", "news"), ("7", "list")]
    db[1][0] = _row(items=["1"], url="https://www.sec.gov/Archives/edgar/data/0000320193/000032019326000024/")
    with pytest.warns(UserWarning, match=f"E2 {ACC}"):
        (row,) = reports(exhibits=False)
    assert row.text.startswith("FORM 8-K\nItem 5.") and "BY-LAWS" in row.text  # one row: the full text, no text is lost


def test_e2_an_item_heading_in_an_attached_document_is_not_an_item_of_the_filing(db, sec):
    db[1][0] = _row(items=["5", "7"], url="https://www.sec.gov/Archives/edgar/data/0000320193/000032019326000024/")
    exhibit = _EXHIBIT.replace(b"BY-LAWS\n", b"BY-LAWS\nItem 1. Offices\nItem 5. Votes\n")
    sec.answers[f"{FOLDER}/{ACC}.txt"] = [(200, {}, _8K + exhibit)]
    assert [(r.code, r.text) for r in reports(exhibits=False)] == [("5", "news"), ("7", "list")]


def test_e1_a_document_tag_in_a_text_without_an_sec_header_cuts_nothing_before_it():
    assert current._text(b"Item 5. x\n<DOCUMENT>\n<TEXT>\ny", "x.txt", ACC) == "Item 5. x\n<DOCUMENT>\n<TEXT>\ny"


@pytest.mark.parametrize("url", [
    STORED.replace("000032019326000024", "000032019326000025"),                      # another accession
    STORED.replace("0000320193/", "0001104659/"),                                     # another CIK
    "https://www.sec.gov/Archives/edgar/data/0000320193/000032019326000024/0000320193-26-000024-index.htm".replace(
        "-index.htm", "-index.json"),                                                 # not a document
    "https://www.sec.gov/Archives/edgar/data/0000320193/000032019326000024/a.htm?x=1"])
def test_e5_a_url_that_is_not_a_document_of_the_accession_raises_before_any_call(db, sec, url):
    db[1][0] = _row(url=url)
    with pytest.raises(ValueError, match=f"E5 {ACC}"):
        reports()
    assert sec.calls == []


def test_e5_a_bad_link_of_a_later_filing_raises_before_any_call(db, sec):
    """4 good filings, then a bad link: the 5th filing waits for one of the 4 open ones, thus a late check is seen."""
    for n in range(31, 34):
        acc = f"0000320193-26-0000{n}"
        db[1].append(_row(accession_number=acc, filed_date=dt.date(2026, 11, 3),
                          url=STORED.replace("000032019326000024", acc.replace("-", ""))))
    later = "0000320193-26-000040"
    db[1].append(_row(accession_number=later, filed_date=dt.date(2026, 11, 20), url=STORED))  # another link
    with pytest.raises(ValueError, match=f"E5 {later}"):
        reports()
    assert sec.calls == []


def test_a_refusal_starts_no_more_sec_calls(db, sec, monkeypatch):
    """12 filings: the first is refused after 0.1 s, while 3 others are open. No call starts after the refusal."""
    others = [f"0000320193-26-0001{n:02d}" for n in range(60, 71)]
    db[1][:] = [_row(), *(_row(accession_number=a, filed_date=dt.date(2026, 11, 3),
                               url=STORED.replace("000032019326000024", a.replace("-", ""))) for a in others)]
    starts: list[float] = []

    def fetch(url, user_agent):
        starts.append(time.monotonic())
        time.sleep(0.1 if url == MAIN else 0.3)
        return 200, {}, b"\x81" if url == MAIN else TEXT

    monkeypatch.setattr("arora_data._sec._fetch", fetch)

    async def run():
        with pytest.raises(ValueError, match="E1"):
            await current.usa_current_reports("AAPL", START, END, exhibits=False)
        refused = time.monotonic()
        await asyncio.sleep(0.5)  # the open calls end; a call that waits would start now
        return refused

    refused = asyncio.run(run())
    assert len(starts) == 4  # the refused filing and the 3 open calls
    assert [t for t in starts if t > refused] == []


def test_to_df_and_the_blocking_copy(db):
    df = to_df(reports(), current.ReportPart)
    assert df.columns == ["ticker", "accession_number", "form", "filed_date", "part", "code", "title", "text", "chars"]
    assert df["code"].to_list() == ["2.02", "9.01", "EX-99.1"]
    assert sync.usa_current_reports("AAPL", START, END, exhibits=False)[0].code == "2.02"


def test_e5_a_stored_link_that_sec_does_not_serve_reads_the_full_submission_text(db, sec):
    # NVDA 2000-09-28 links to .../0001.txt, an old document name that SEC does not serve now (P4 pilot, F1).
    txt = f"{FOLDER}/{ACC}.txt"
    sec.answers[MAIN] = [(404, {}, b"")]
    sec.answers[txt] = [(200, {}, b"<SEC-DOCUMENT>\nITEM 2.02. RESULTS\na\nItem 9.01 x\nb\nSIGNATURES\nc\n")]
    assert [(r.code, r.text) for r in reports(exhibits=False)] == [("2.02", "a"), ("9.01", "b")]
    assert [c[0] for c in sec.calls] == [MAIN, txt]


def test_e5_a_filing_with_no_file_at_sec_gives_no_row_and_a_warning(db, sec):
    sec.answers[MAIN] = [(404, {}, b"")]
    sec.answers[f"{FOLDER}/{ACC}.txt"] = [(404, {}, b"")]
    with pytest.warns(UserWarning, match=f"^E5 {ACC}: SEC has no file for this filing"):
        assert reports() == []


def test_e5_a_folder_link_with_no_full_submission_text_is_tried_once(db, sec):
    txt = f"{FOLDER}/{ACC}.txt"
    db[1][0] = _row(url=f"{FOLDER}/")
    sec.answers[txt] = [(404, {}, b"")]
    with pytest.warns(UserWarning, match=f"^E5 {ACC}: SEC has no file for this filing"):
        assert reports(exhibits=False) == []
    assert [c[0] for c in sec.calls] == [txt]


def test_e3_a_header_that_stays_busy_gives_the_items_and_a_warning(db, sec):
    # WMT 2006-06-07: the header page gave 504 on 4 of 4 tries (P4 pilot, F2).
    sec.answers[HDR] = [(504, {}, b"")] * 4
    busy = f"^E3 {ACC}: SEC was busy or not reachable for the filing header .* a later call tries again"
    with pytest.warns(UserWarning, match=busy):
        rows = reports()
    assert [(r.part, r.code) for r in rows] == [("item", "2.02"), ("item", "9.01")]
    assert [c[0] for c in sec.calls] == [MAIN, HDR, HDR, HDR, HDR]
    assert not _sec._cache_path(HDR, None).exists()


@pytest.mark.parametrize("error", [_sec.SecBlocked, _sec.SecError])
@pytest.mark.parametrize("url", [MAIN, HDR])
def test_another_sec_error_still_raises(db, sec, monkeypatch, error, url):
    """Only SecNotFound (404) and SecUnavailable (busy after the retries) become warnings (QA on 5432504)."""
    real = _sec.get

    async def get(asked, parse, version=None):
        if asked == url:
            raise error(f"T0: {asked}")
        return await real(asked, parse, version)

    monkeypatch.setattr(_sec, "get", get)
    with pytest.raises(error, match="T0: "):
        reports()
