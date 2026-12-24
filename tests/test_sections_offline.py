"""usa_report_sections(): the index (filings.filings, one form), one row for each asked section, and the rules S1-S5 of
reports/functions_onDemand_2026-12-18/PLAN.md, section 3. The database and the SEC transport are faked (conftest.py):
no test sends a call to SEC or reads prod.

REAL SEC file (tests/fixtures/sec/10k): the main document of the AAPL 10-K 0000320193-26-000026 (Coverage, 2026-12-18
04:31 ET, byte-identical, gzip). HAND-MADE, not SEC files: the 10-Q (TENQ), the EX-13 cases and the .txt case below.
No real 10-Q, EX-13 or plain-text 10-K is on disk."""
import asyncio
import datetime as dt
import gzip
import re
import time
import warnings
from pathlib import Path

import pytest

from arora_data import _sec, usa_filings, usa_industry, sections, sync
from arora_data.frames import to_df

FX = Path(__file__).parent / "fixtures" / "sec" / "10k"
ACC = "0000320193-26-000026"
FOLDER = "https://www.sec.gov/Archives/edgar/data/320193/000032019326000026"
MAIN, HDR = f"{FOLDER}/aapl-20260926.htm", f"{FOLDER}/{ACC}-index-headers.html"
STORED = "https://www.sec.gov/Archives/edgar/data/0000320193/000032019326000026/aapl-20260926.htm"
START, END = dt.date(2026, 9, 1), dt.date(2026, 12, 18)
TEXT = gzip.decompress((FX / "aapl-20260926.htm.gz").read_bytes())
TENQ = ("<html><body><p>Table of Contents</p><p>Part I</p><p>Item 1. Financial Statements</p><p>Item 2. MD&amp;A</p>"
        "<p>Part II</p><p>Item 1A. Risk Factors</p>"
        "<p>PART I — FINANCIAL INFORMATION</p><p>Item 1. Financial Statements</p><p>Balance sheet.</p>"
        "<p>Item 2. Management’s Discussion and Analysis</p><p>Sales grew.</p>"  # to the Part II heading
        "<p>PART II — OTHER INFORMATION</p><p>Item 1. Legal Proceedings</p><p>None.</p>"
        "<p>Item 1A. Risk Factors</p><p>No change.</p>"  # to Part II Item 2
        "<p>Item 2. Unregistered Sales of Equity Securities</p><p>None sold.</p>"  # not in the scope (Part I Item 2 is)
        "<p>SIGNATURES</p><p>Signed.</p></body></html>").encode()
REFERENCE = ("<p>Item 1. Business</p><p>We make things.</p><p>Item 7. Management’s Discussion and Analysis</p><p>The "
             "information is incorporated herein by reference to the Annual Report to Shareholders (Exhibit 13).</p>"
             "<p>Item 8. Financial Statements</p>").encode()


def _doc(kind: str, seq: int, name: str) -> str:
    return (f"&lt;DOCUMENT&gt;\n&lt;TYPE&gt;{kind}\n&lt;SEQUENCE&gt;{seq}\n&lt;FILENAME&gt;{name}\n"
            f"&lt;DESCRIPTION&gt;{kind}\n&lt;TEXT&gt;\n&lt;/DOCUMENT&gt;\n")


HEADER13 = (f"<PRE>{_doc('10-K', 1, 'aapl-20260926.htm')}{_doc('EX-10.1', 2, 'ex10.htm')}"
            f"{_doc('EX-13.1', 3, 'ex13.htm')}{_doc('EX-13.2', 4, 'ex13b.htm')}</PRE>").encode()


def _row(**change: object) -> dict:
    return {"ticker": "AAPL", "cik": "0000320193", "form": "10-K", "filed_date": dt.date(2026, 11, 3),
            "period_of_report": dt.date(2026, 9, 26), "accession_number": ACC, "url": STORED, "items": None,
            "acceptance_datetime": None, "is_xbrl": True, "size_bytes": 9_000_000, **change}


@pytest.fixture
def db(monkeypatch, sec):
    """AAPL: one stored 10-K, the fiscal year 2026."""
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
    monkeypatch.setattr(sections, "today_et", lambda: dt.date(2026, 12, 18))
    return reads, stored


def report(ticker="AAPL", start=START, end=END, **kw):
    return asyncio.run(sections.usa_report_sections(ticker, start, end, **kw))


def test_a_10k_gives_the_five_sections_of_its_body_with_one_call(db, sec):
    rows = report()
    assert [c[0] for c in sec.calls] == [MAIN]  # no zero-padded CIK: that is a 301 at SEC (T3)
    assert [(r.part, r.item, r.title) for r in rows] == [
        (None, "1", "Business"), (None, "1A", "Risk Factors"), (None, "1C", "Cybersecurity"),
        (None, "7", "Management’s Discussion and Analysis of Financial Condition and Results of Operations"),
        (None, "7A", "Quantitative and Qualitative Disclosures About Market Risk")]
    assert {(r.ticker, r.accession_number, r.form, r.filed_date, r.period_of_report) for r in rows} == {
        ("AAPL", ACC, "10-K", dt.date(2026, 11, 3), dt.date(2026, 9, 26))}
    assert [r.chars for r in rows] == [len(r.text) for r in rows] == [20_723, 86_530, 2_675, 17_520, 2_951]
    assert rows[0].text.startswith("Company Background\nThe Company designs, manufactures and markets smartphones")
    assert rows[1].text.endswith("Apple Inc. | 2026 Form 10-K | 19")  # to Item 1B: the page footer stays
    assert rows[2].text.endswith("Item 1A of this Form 10-K under the heading “Risk Factors.”")  # to Item 2
    assert rows[4].text.endswith("Apple Inc. | 2026 Form 10-K | 30")  # to Item 8
    assert db[0] == [("industry", "AAPL"), ("filings", "AAPL", START, END, ["10-K", "10-K405"])]


def test_s1_the_table_of_contents_is_not_a_section(db):
    rows = report(sections=["1a"])
    assert rows[0].text.startswith("The following summarizes factors that could have a material adverse effect")


def test_a_second_call_sends_no_sec_call(db, sec):
    assert report() == report()
    assert len(sec.calls) == 1


def test_the_sections_filter(db):
    assert [r.item for r in report(sections=[" 7a", "1C"])] == ["1C", "7A"]


@pytest.mark.parametrize("bad", ["1A", [], ["2"], ["8"], ["II-1A"], [1]])
def test_a_bad_sections_value_raises(db, bad):
    with pytest.raises(ValueError, match="sections"):
        report(sections=bad)


def test_the_form_any_case_and_a_bad_form(db):
    db[1][0] = _row(form="10-K/A")
    assert len(report(form=" 10-k/a")) == 5
    assert db[0][-1] == ("filings", "AAPL", START, END, ["10-K/A"])
    with pytest.raises(ValueError, match="form '20-F'"):
        report(form="20-F")


def test_an_unknown_ticker_and_bad_dates_raise(db):
    with pytest.raises(ValueError, match="ZZZZ9"):
        report("ZZZZ9")
    with pytest.raises(ValueError):
        report(start=END, end=START)


def test_the_end_defaults_to_today(db):
    asyncio.run(sections.usa_report_sections("AAPL", START))
    assert db[0][-1] == ("filings", "AAPL", START, dt.date(2026, 12, 18), ["10-K", "10-K405"])


def test_a_section_that_the_report_does_not_have_gives_a_warning_and_no_row(db, sec):
    sec.answers[MAIN] = [(200, {}, TEXT.replace(b"Item 1C.", b"Note 1C."))]  # as a 10-K before 2023
    with pytest.warns(UserWarning, match=f"{ACC}: the 10-K has no heading for Item 1C$"):
        rows = report()
    assert [r.item for r in rows] == ["1", "1A", "7", "7A"]


def test_all_sections_found_gives_no_warning(db):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert len(report()) == 5


def test_s2_items_out_of_the_order_of_the_form_raise(db, sec):
    sec.answers[MAIN] = [(200, {}, b"<p>Item 1. Business</p><p>a</p><p>Item 7. MD&amp;A</p><p>b</p>"
                                   b"<p>Item 1A. Risk Factors</p><p>c</p>")]
    with pytest.raises(ValueError, match=re.escape(f"S2 {ACC}: the item headings are not in the order of the form: "
                                                   "['1', '7', '1A']")):
        report()


def test_s3_an_item_that_refers_to_exhibit_13_gives_the_text_of_the_ex_13(db, sec):
    sec.answers[MAIN] = [(200, {}, REFERENCE)]
    sec.answers[HDR] = [(200, {}, HEADER13)]
    sec.answers[f"{FOLDER}/ex13.htm"] = [(200, {}, b"<p>Management's discussion: sales grew.</p>")]
    sec.answers[f"{FOLDER}/ex13b.htm"] = [(200, {}, b"<p>Financial review.</p>")]
    with pytest.warns(UserWarning, match="no heading for Item 1A, Item 1C, Item 7A"):
        rows = report()
    ex13 = "Management's discussion: sales grew.\nFinancial review."  # each EX-13, in the order of the header
    assert [(r.item, r.text, r.chars) for r in rows] == [("1", "We make things.", 15), ("7", ex13, 54)]
    assert [c[0] for c in sec.calls] == [MAIN, HDR, f"{FOLDER}/ex13.htm", f"{FOLDER}/ex13b.htm"]


def test_s3_a_reference_that_names_only_the_annual_report_gives_the_ex_13(db, sec):
    note = ("The information that this item asks for is incorporated herein by reference to the sections "
            "Financial Review and Market Risk of the 2026 Annual Report to Shareholders. ") * 3  # about 500 chars
    sec.answers[MAIN] = [(200, {}, f"<p>Item 7. MD&amp;A</p><p>{note}</p><p>Item 8. Statements</p>".encode())]
    sec.answers[HDR] = [(200, {}, HEADER13)]
    sec.answers[f"{FOLDER}/ex13.htm"] = [(200, {}, b"<p>Sales grew.</p>")]
    sec.answers[f"{FOLDER}/ex13b.htm"] = [(200, {}, b"<p>Rates rose.</p>")]
    assert 400 < len(note) < 600 and "Exhibit 13" not in note
    assert [(r.item, r.text, r.chars) for r in report(sections=["7"])] == [("7", "Sales grew.\nRates rose.", 23)]


def test_s3_an_item_that_refers_to_the_proxy_statement_is_the_text_itself(db, sec):
    proxy = b"The information is incorporated by reference to the 2027 Proxy Statement."
    sec.answers[MAIN] = [(200, {}, b"<p>Item 7. MD&amp;A</p><p>" + proxy + b"</p><p>Item 8. Statements</p>")]
    assert [(r.item, r.text) for r in report(sections=["7"])] == [("7", proxy.decode())]
    assert [c[0] for c in sec.calls] == [MAIN]


def test_s3_a_long_item_that_names_exhibit_13_is_the_text_itself(db, sec):
    long = b"The Annual Report to Shareholders (Exhibit 13) is incorporated by reference. " + b"x" * 2_000
    sec.answers[MAIN] = [(200, {}, REFERENCE.replace(b"<p>Item 8.", b"<p>" + long + b"</p><p>Item 8."))]
    rows = report(sections=["7"])
    assert rows[0].chars > 2_000 and [c[0] for c in sec.calls] == [MAIN]


@pytest.mark.parametrize("header,error", [((200, {}, HEADER13.replace(b"EX-13.", b"EX-99.")), "has no EX-13"),
                                          ((404, {}, b""), "SEC has no filing header")])
def test_s3_no_ex_13_raises_with_the_accession(db, sec, header, error):
    sec.answers[MAIN] = [(200, {}, REFERENCE)]
    sec.answers[HDR] = [header]
    with pytest.raises(ValueError, match=f"S3 {ACC}: an item refers to Exhibit 13, and .*{error}"):
        report(sections=["7"])


def test_s4_a_10q_gives_part_i_item_2_and_part_ii_item_1a(db, sec):
    db[1][0] = _row(form="10-Q", url=STORED.replace("aapl-20260926.htm", "q.htm"))
    sec.answers[f"{FOLDER}/q.htm"] = [(200, {}, TENQ)]
    rows = report(form="10-Q")
    assert [(r.part, r.item, r.title, r.text) for r in rows] == [
        ("I", "2", "Management’s Discussion and Analysis", "Sales grew."), ("II", "1A", "Risk Factors", "No change.")]
    assert [r.item for r in report(form="10-Q", sections=["1a"])] == ["1A"]


def test_s4_a_10q_with_no_part_ii_raises(db, sec):
    db[1][0] = _row(form="10-Q", url=STORED.replace("aapl-20260926.htm", "q.htm"))
    sec.answers[f"{FOLDER}/q.htm"] = [(200, {}, TENQ.replace(b"PART II", b"OTHER").replace(b"Part II", b"Other"))]
    with pytest.raises(ValueError, match=f"S4 {ACC}: no Part I and Part II headings in this order"):
        report(form="10-Q")


def test_s4_a_last_part_i_heading_after_the_last_part_ii_heading_raises(db, sec):
    db[1][0] = _row(form="10-Q", url=STORED.replace("aapl-20260926.htm", "q.htm"))
    sec.answers[f"{FOLDER}/q.htm"] = [(200, {}, TENQ.replace(b"PART II", b"OTHER"))]  # Part II in the contents only
    with pytest.raises(ValueError, match=f"S4 {ACC}: no Part I and Part II headings in this order"):
        report(form="10-Q")


def test_a_last_section_ends_at_the_signature_and_a_heading_in_any_case(db, sec):
    # A heading in a table: the title is in the next cell, thus on the next line.
    sec.answers[MAIN] = [(200, {}, "<p>Item 1a \u2014 Risk Factors</p><p>Risks.</p>"
                                   "<table><tr><td>Item 7A.</td><td>Market Risk</td></tr></table>"
                                   "<p>Rates.</p><p>SIGNATURE</p><p>Signed.</p>".encode())]
    with pytest.warns(UserWarning):
        rows = report()
    assert [(r.item, r.title, r.text) for r in rows] == [("1A", "Risk Factors", "Risks."),
                                                         ("7A", "Market Risk", "Rates.")]


def test_a_last_heading_with_no_title_and_no_text(db, sec):
    sec.answers[MAIN] = [(200, {}, b"<p>Item 1. Business</p><p>We make things.</p><p>Item 7A.</p>")]
    with pytest.warns(UserWarning):
        rows = report()
    assert [(r.item, r.title, r.text, r.chars) for r in rows] == [("1", "Business", "We make things.", 15),
                                                                ("7A", None, "", 0)]


def test_a_section_ends_at_a_part_heading(db, sec):
    sec.answers[MAIN] = [(200, {}, b"<p>Item 1C. Cybersecurity</p><p>We guard.</p><p>PART II</p>"
                                   b"<p>Item 7. MD&amp;A</p><p>Sales.</p>")]
    with pytest.warns(UserWarning):
        assert [(r.item, r.text) for r in report()] == [("1C", "We guard."), ("7", "Sales.")]


def test_s2_in_one_part_of_a_10q(db, sec):
    db[1][0] = _row(form="10-Q", url=STORED.replace("aapl-20260926.htm", "q.htm"))
    sec.answers[f"{FOLDER}/q.htm"] = [(200, {}, TENQ.replace(
        b"<p>Item 1. Legal Proceedings</p><p>None.</p><p>Item 1A. Risk Factors</p><p>No change.</p>",
        b"<p>Item 1A. Risk Factors</p><p>No change.</p><p>Item 1. Legal Proceedings</p><p>None.</p>"))]
    with pytest.raises(ValueError, match=f"S2 {ACC}: the item headings of Part II are not in the order"):
        report(form="10-Q")


def test_s5_a_plain_text_report_has_the_same_heading_rules(db, sec):
    db[1][0] = _row(url=STORED.replace("aapl-20260926.htm", "k.txt"))
    plain = (b"<DOCUMENT>\n<TYPE>10-K\n<TEXT>\nITEM 1. BUSINESS\n  We sell <b>PCs</b>.\n"
             b"ITEM 7. MANAGEMENT'S DISCUSSION\nSales grew.\nITEM 8. STATEMENTS\n")
    sec.answers[f"{FOLDER}/k.txt"] = [(200, {}, plain)]
    with pytest.warns(UserWarning):
        rows = report()
    assert [(r.item, r.title, r.text) for r in rows] == [("1", "BUSINESS", "We sell <b>PCs</b>."),
                                                         ("7", "MANAGEMENT'S DISCUSSION", "Sales grew.")]


def test_e5_a_bad_link_of_a_later_filing_raises_before_any_call(db, sec):
    """4 good filings, then a bad link: the 5th filing waits for one of the 4 open ones, thus a late check is seen."""
    for n in range(31, 34):
        acc = f"0000320193-26-0000{n}"
        db[1].append(_row(accession_number=acc, filed_date=dt.date(2026, 11, 4),
                          url=STORED.replace("000032019326000026", acc.replace("-", ""))))
    db[1].append(_row(accession_number="0000320193-26-000040", filed_date=dt.date(2026, 11, 20)))  # another link
    with pytest.raises(ValueError, match="E5 0000320193-26-000040"):
        report()
    assert sec.calls == []


def test_e1_an_open_tag_raises_and_is_not_cached(db, sec):
    sec.answers[MAIN] = [(200, {}, b"<title>Form 10-K<body><p>Item 1. Business</p>")]
    with pytest.raises(ValueError, match=f"E1 {ACC}: aapl-20260926.htm has an open title"):
        report()
    assert _sec.sec_cache_info().files == 0


def test_a_refusal_starts_no_more_sec_calls(db, sec, monkeypatch):
    """12 filings: the first is refused after 0.1 s, while 3 others are open. No call starts after the refusal."""
    others = [f"0000320193-26-0001{n:02d}" for n in range(60, 71)]
    db[1][:] = [_row(), *(_row(accession_number=a, filed_date=dt.date(2026, 11, 4),
                               url=STORED.replace("000032019326000026", a.replace("-", ""))) for a in others)]
    starts: list[float] = []

    def fetch(url, user_agent):
        starts.append(time.monotonic())
        time.sleep(0.1 if url == MAIN else 0.3)
        return 200, {}, b"\x81" if url == MAIN else TEXT

    monkeypatch.setattr("arora_data._sec._fetch", fetch)

    async def run():
        with pytest.raises(ValueError, match="E1"):
            await sections.usa_report_sections("AAPL", START, END)
        refused = time.monotonic()
        await asyncio.sleep(0.5)  # the open calls end; a call that waits would start now
        return refused

    refused = asyncio.run(run())
    assert len(starts) == 4  # the refused filing and the 3 open calls
    assert [t for t in starts if t > refused] == []


def test_to_df_and_the_blocking_copy(db):
    df = to_df(report(sections=["1C"]), sections.ReportSection)
    assert df.columns == ["ticker", "accession_number", "form", "filed_date", "period_of_report", "part", "item",
                          "title", "text", "chars"]
    assert df["chars"].to_list() == [2_675]
    assert sync.usa_report_sections("AAPL", START, END, sections=["7a"])[0].item == "7A"


def test_a_10k405_is_read_with_form_10k_and_keeps_its_form(db, sec):
    db[1][0] = _row(form="10-K405")  # the 10-K with the Item 405 box, used until 2003
    rows = report()
    assert {r.form for r in rows} == {"10-K405"} and [r.item for r in rows] == ["1", "1A", "1C", "7", "7A"]
    assert [r.item for r in report(form="10-K/A")] == []  # 10-K/A reads the amendments only


def test_a_paper_filing_gives_no_row_and_a_warning_with_the_accession(db, sec):
    paper = "9999999997-02-037872"  # JPM's paper 10-K/A of 2002-06-28: no document at SEC
    db[1].append(_row(accession_number=paper, form="10-K", filed_date=dt.date(2026, 11, 20), url=(
        f"https://www.sec.gov/Archives/edgar/data/0000320193/{paper.replace('-', '')}/{paper}.paper")))
    with pytest.warns(UserWarning, match=f"^1 paper filings have no document at SEC, thus no row: {paper}$"):
        rows = report()
    assert {r.accession_number for r in rows} == {ACC} and [c[0] for c in sec.calls] == [MAIN]


def test_e5_a_stored_link_that_sec_does_not_serve_reads_the_full_submission_text(db, sec):
    txt = f"{FOLDER}/{ACC}.txt"
    sec.answers[MAIN] = [(404, {}, b"")]
    sec.answers[txt] = [(200, {}, b"Item 1A. Risk Factors\nRisks.\nItem 2. Properties\nA campus.\n")]
    assert [(r.item, r.text) for r in report(sections=["1A"])] == [("1A", "Risks.")]
    assert [c[0] for c in sec.calls] == [MAIN, txt]


def test_e5_a_filing_with_no_file_at_sec_gives_no_row_and_a_warning(db, sec):
    sec.answers[MAIN] = [(404, {}, b"")]
    sec.answers[f"{FOLDER}/{ACC}.txt"] = [(404, {}, b"")]
    with pytest.warns(UserWarning, match=f"^E5 {ACC}: SEC has no file for this filing") as caught:
        assert report() == []
    assert len(caught) == 1  # no "no heading" warning: the filing has no text at all


@pytest.mark.parametrize("error", [_sec.SecBlocked, _sec.SecError])
def test_another_sec_error_on_the_main_document_still_raises(db, sec, monkeypatch, error):
    async def get(asked, parse, version=None):
        raise error(f"T0: {asked}")

    monkeypatch.setattr(_sec, "get", get)
    with pytest.raises(error, match="T0: "):
        report()
