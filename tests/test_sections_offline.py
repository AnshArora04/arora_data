"""usa_report_sections(): the index (filings.filings, one form), one row for each asked section, and the rules S1-S5 of
reports/functions_onDemand_2026-12-18/PLAN.md, section 3. The database and the SEC transport are faked (conftest.py):
no test sends a call to SEC or reads prod.

REAL SEC file (tests/fixtures/sec/10k): the main document of the AAPL 10-K 0000320193-26-000026 (Coverage, 2026-12-18
04:31 ET, byte-identical, gzip). HAND-MADE, not SEC files: the 10-Q (TENQ), the EX-13 cases and the .txt case below.
No real 10-Q, EX-13 or plain-text 10-K is on disk."""
import asyncio
import datetime as dt
import gzip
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


def split(html, form="10-K"):
    """(item, text) of the made-up report, and the S2 warnings."""
    row = _row(form=form, url=STORED.replace("aapl-20260926.htm", "x.txt"))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        rows = _run(row, html)
    return [(r.item, r.text) for r in rows], [str(w.message) for w in caught if str(w.message).startswith("S2")]


def _run(row, text):
    async def main(_row):
        return text

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sections.current, "_main", main)
        kind = sections._FORMS[row["form"]]
        return asyncio.run(sections._filing("AAPL", row, kind, set(sections._SCOPE[kind])))


LONG = "The text of the item. " * 200  # 4,400 characters


def test_s1_a_sentence_or_a_page_header_that_repeats_a_heading_does_not_cut_the_section():
    # A page header repeats the heading of its item.
    assert split(f"Item 7. MD&A\n{LONG}\nItem 7. MD&A (continued)\nThe end.\nItem 8. Statements\nNumbers.")[0] == [
        ("7", f"{LONG}\nItem 7. MD&A (continued)\nThe end.")]
    # The most text is after the page header: the first page stays in the section.
    assert split(f"Item 7. MD&A\nThe start.\nItem 7. MD&A (continued)\n{LONG}\nItem 8. Statements\nNumbers.")[0] == [
        ("7", f"The start.\nItem 7. MD&A (continued)\n{LONG.strip()}")]
    # The last heading of the report is a sentence.
    assert split(f"Item 7. MD&A\n{LONG}\nItem 1 of this report has more.")[0] == [
        ("7", f"{LONG}\nItem 1 of this report has more.")]
    # A sentence names an earlier item, after the body.
    body = f"Item 1. Business\nWe sell.\nItem 1A. Risk Factors\n{LONG}\nItem 7. MD&A\n{LONG}"
    assert split(f"{body}\nItem 1A of this report has the risks.\nItem 8. Statements\nNumbers.")[0] == [
        ("1", "We sell."), ("1A", LONG.strip()), ("7", f"{LONG}\nItem 1A of this report has the risks.")]


def no_s2(text, form="10-K"):
    rows, texts = split(text, form)
    assert texts == []
    return rows


HEAD = "Part I\nItem 1. Statements\nNumbers.\n"


def test_s1_a_line_of_a_sentence_with_a_later_item_does_not_cut_the_section():
    # QA 2, 2026-12-26: a sentence in a long section has more text after it than a short real heading.
    line = "Item 7A of this report describes the risk."
    assert no_s2(f"Item 7. MD&A\n{LONG}\n{line}\n{LONG}\nItem 7A. Market Risk\nNone.\nItem 8. Statements\nN.") == [
        ("7", f"{LONG}\n{line}\n{LONG.strip()}"), ("7A", "None.")]
    line = "Item 1B of this report has none."
    assert no_s2(f"Item 1A. Risk\n{LONG}\n{line}\n{LONG}\nItem 1B. Comments\nNone.\nItem 2. Properties\nN.") == [
        ("1A", f"{LONG}\n{line}\n{LONG.strip()}")]
    line = "Item 3 of this report has more."
    text = f"{HEAD}Item 2. MD&A\n{LONG}\n{line}\n{LONG}\nItem 3. Market\nNone.\nPart II\nItem 1A. Risk\nNo change of the risks."
    assert no_s2(text, "10-Q") == [("2", f"{LONG}\n{line}\n{LONG.strip()}"), ("1A", "No change of the risks.")]


@pytest.mark.parametrize("line", ['Item 2. "Management\'s Discussion" has more.', "Item 2. “Management’s Discussion” has more.",
                                  "Item 2, Management's Discussion, has more."])
def test_s1_a_quoted_title_or_a_comma_is_a_sentence(line):
    # The shape of a real 10-Q of 2010: the sentence stands before the short Item 1A, with much text after it.
    text = (f"{HEAD}Item 2. MD&A\nSales grew in each region.\nPart II\nItem 1. Legal Proceedings\nSee\n{line}\n{LONG}\nItem 1A. Risk Factors\n"
            "No change of the risks.\nItem 6. Exhibits\nNone.")
    assert no_s2(text, "10-Q") == [("2", "Sales grew in each region."), ("1A", "No change of the risks.")]


def test_s1_a_small_letter_after_a_point_is_a_heading():
    assert no_s2("Item 7. md&a\nSales grew in each region.\nItem 7A - market risk\nRates rose in each region.\nItem 8. Statements\nN.") == [
        ("7", "Sales grew in each region."), ("7A", "Rates rose in each region.")]


def test_s1_a_part_heading_that_is_a_page_header_does_not_start_the_part_again():
    # Part II comes again on each page, with the same item or with the next one.
    text = (f"{HEAD}Item 2. MD&A\nSales grew in each region.\nItem 3. Market\nNone.\nPart II. Other Information\nItem 1. Legal\nNo.\n"
            f"Item 1A. Risk\n{LONG}\nPart II. Other Information\nItem 1A. Risk (continued)\nThe end.\n"
            "Part II. Other Information\nItem 6. Exhibits\nNone.")
    assert no_s2(text, "10-Q") == [("2", "Sales grew in each region."), ("1A", f"{LONG}\nPart II. Other Information\nItem 1A. Risk (continued)\n"
                                                    "The end.\nPart II. Other Information")]
    text = (f"{HEAD}Item 2. MD&A\n{LONG}\nPart I\nItem 2. MD&A (continued)\nThe end.\nItem 3. Market\nNone.\nPart II\n"
            "Item 1A. Risk\nNo change of the risks.")
    assert no_s2(text, "10-Q")[0] == ("2", f"{LONG}\nPart I\nItem 2. MD&A (continued)\nThe end.")


def test_s1_a_part_heading_after_which_the_items_start_again_starts_the_part():
    # The first Part II is in the table of contents: only the item after the second one shows it.
    text = (f"Part I\nItem 1. Statements\nItem 2. MD&A\n27\nPart II\nItem 1. Legal\nItem 2. MD&A\n{LONG}\nItem 3. Market\nNone.\n"
            "Part II\nItem 1A. Risk\nNo.")
    assert split(text, "10-Q")[0] == [("2", LONG.strip()), ("1A", "No.")]


def test_s1_a_last_heading_of_an_earlier_item_does_not_take_the_place_of_the_body():
    assert split(f"Item 7. MD&A\n{LONG}\nItem 1. Business")[0] == [("7", f"{LONG}\nItem 1. Business")]


def test_s2_an_item_of_another_part_or_form_in_a_section_gives_no_warning():
    line = "Item 7A. Market Risk"  # of the 10-K, in Part I Item 2 of a 10-Q
    text = f"{HEAD}Item 2. MD&A\nSee\n{line}\nSales.\nItem 3. Market\nNone.\nPart II\nItem 1A. Risk\nNo change of the risks."
    assert no_s2(text, "10-Q") == [("2", f"See\n{line}\nSales."), ("1A", "No change of the risks.")]


def test_s2_an_earlier_heading_of_the_next_item_in_the_section_gives_a_warning():
    text = (f"Item 7. MD&A\nSales.\nItem 7A. Market Risk\nItem 8. Statements\nItem 7A. Market Risk\n{LONG}\n"
            "Item 8. Statements\nN.")
    assert split(text)[1] == [f"S2 {ACC}: look at Item 7: the section holds a heading of Item 7A"]


CONTENTS_Q = "Part I\nItem 1. Statements\nItem 2. MD&A\nPart II\nItem 1. Legal\nItem 1A. Risk Factors\nItem 6. Exhibits\n"


@pytest.mark.parametrize(("one", "two"), [
    ("PART I, FINANCIAL INFORMATION", "PART II, OTHER INFORMATION"), ("PART I", "PART II, OTHER INFORMATION"),
    ("PART I", 'PART II "OTHER INFORMATION"'), ("Part I, Financial Information", "Part II; Other Information"),
    ("Part I financial information", "part ii other information"), ("PART I", "PART II, EXHIBITS AND OTHER ITEMS")])
def test_s4_a_part_heading_with_a_comma_or_a_quoted_title_starts_the_part(one, two):
    text = (f"{CONTENTS_Q}{one}\nItem 1. Statements\nBalance.\nItem 2. MD&A\n{LONG}\n{two}\nItem 1. Legal\nNone.\n"
            f"Item 1A. Risk Factors\n{LONG}{LONG}\nItem 6. Exhibits\nList.")
    assert no_s2(text, "10-Q") == [("2", LONG.strip()), ("1A", (LONG + LONG).strip())]


def test_s4_a_sentence_with_the_other_part_does_not_start_a_part():
    text = (f"{CONTENTS_Q}PART I\nItem 2. MD&A\nSales grew in each region.\nPART II\nItem 1A. Risk Factors\nSee\nPart I of this report.\n{LONG}\n"
            "Item 6. Exhibits\nList.")
    assert no_s2(text, "10-Q") == [("2", "Sales grew in each region."), ("1A", f"See\nPart I of this report.\n{LONG.strip()}")]


def test_s4_the_part_headings_of_a_table_of_contents_with_no_items_do_not_start_a_part():
    text = f"Part I\nPart II\nPart I\nItem 1. Statements\nN.\nItem 2. MD&A\n{LONG}\nPart II\nItem 6. Exhibits\nList."
    assert no_s2(text, "10-Q") == [("2", LONG.strip())]


W = "Plain text of the section. " * 100


@pytest.mark.parametrize("line", ["Part II, Other Information, Item 1A. Risk Factors of this report lists the risks.",
                                  "Part II. Other Information", "Part II"])
def test_s4_a_line_about_part_ii_with_no_item_before_the_heading_does_not_cut_part_i(line):
    # QA 2, 2026-12-27: Part I has no Item 3 or 4, thus no item stands between the line and the real heading.
    two = f"{W}\n{line}\n{W.strip()}"
    text = (f"PART I. FINANCIAL INFORMATION\nItem 1. Statements\nN.\nItem 2. MD&A\n{two}\nPART II. OTHER INFORMATION\n"
            f"Item 1. Legal\nNone.\nItem 1A. Risk Factors\n{W}\nItem 6. Exhibits\nList.")
    assert no_s2(text, "10-Q") == [("2", two), ("1A", W.strip())]


def test_s1_a_page_header_after_a_part_heading_with_its_item_does_not_start_the_part_again():
    # The first item of the part is on the part line: Item 1A is the only item that goes on after the page header.
    text = (f"{HEAD}Item 2. MD&A\n{W}\nPART II, ITEM 1A. RISK FACTORS\n{W}\nPART II\nItem 1A. Risk Factors (continued)\n"
            f"{W}\nItem 6. Exhibits\nList.")
    first = "PART II, ITEM 1. LEGAL PROCEEDINGS\nNone.\nPART II\nItem 1A. Risk Factors"
    assert no_s2(text.replace("PART II, ITEM 1A. RISK FACTORS", first), "10-Q") == [
        ("2", W.strip()), ("1A", f"{W}\nPART II\nItem 1A. Risk Factors (continued)\n{W.strip()}")]


@pytest.mark.parametrize("contents", ["", "PART I\nItem 1. Statements\nItem 2. MD&A\nPART II\nItem 1. Legal\nItem 1A. Risk Factors\n"])
def test_s4_a_10q_has_no_part_iii(contents):
    two, legal = f"{W}\nPart III of our Form 10-K has more.\n{W.strip()}", "Part II, Item 1. Legal Proceedings"
    text = (f"{contents}PART I\nItem 1. Statements\nN.\nItem 2. MD&A\n{two}\n{legal}\nNone.\nItem 1A. Risk Factors\n{two}\n"
            "Item 6. Exhibits\nList.")
    assert split(text, "10-Q") == ([("2", two), ("1A", two)], [part_end(legal)])


@pytest.mark.parametrize(("heading", "item"), [("Item 1 and 2. Business and Properties", "1"), ("Item 7 and 7A. MD&A", "7"),
                                               ("Item 7 & 7A. MD&A", "7")])
def test_s1_a_heading_of_two_items_is_a_heading(heading, item):
    assert split(f"{heading}\n{W}\nItem 8. Statements\nN.")[0] == [(item, W.strip())]


def test_s1_a_sentence_about_two_items_is_no_heading():
    risks = f"{W}\nItem 7 and 7A of this report have more.\n{W.strip()}"
    assert split(f"Item 1A. Risk Factors\n{risks}\nSIGNATURES\nSigned.")[0] == [("1A", risks)]


def test_a_section_of_a_10k_ends_at_part_iii():
    assert split(f"Item 7A. Market Risk\n{W}\nPART III\nThe directors.")[0] == [("7A", W.strip())]


def part_end(line, item="Part I Item 2"):
    return f"S2 {ACC}: look at {item}: it ends at the line {line!r}: a part heading, or a sentence"


@pytest.mark.parametrize(("one", "two", "warned"), [
    ("PART I, ITEM 1. FINANCIAL STATEMENTS", "PART II, ITEM 1. LEGAL PROCEEDINGS", False),
    ("PART I\nItem 1. Financial Statements", "PART II ITEM 1. LEGAL PROCEEDINGS", False),
    ("Part I, Item 1. Financial Statements", "Part II, Item 1. Legal Proceedings", True)])
def test_s4_a_part_heading_with_an_item_after_it_starts_the_part(one, two, warned):
    # QA 2, 2026-12-27: the table of contents has clear part headings, the body has "PART II, ITEM 1".
    contents = CONTENTS_Q.replace("Part I\n", "PART I. FINANCIAL INFORMATION\n").replace("Part II\n", "PART II. OTHER INFORMATION\n")
    text = f"{contents}{one}\nBalance.\nItem 2. MD&A\n{LONG}\n{two}\nNone.\nItem 1A. Risk Factors\n{LONG}\nItem 6. Exhibits\nList."
    assert split(text, "10-Q") == ([("2", LONG.strip()), ("1A", LONG.strip())], [part_end(two)] * warned)


@pytest.mark.parametrize("line", ["Part II Item 1A of this report lists the risks.", "Part II. Item 1A lists the risks.",
                                  "Part II, Item 1A of this report lists the risks."])
@pytest.mark.parametrize("two", ["PART II\nItem 1. Legal", "Part II, Other Information\nItem 1. Legal"])
def test_s4_a_sentence_about_part_ii_does_not_cut_the_last_item_of_part_i(line, two):
    text = f"{HEAD}Item 2. MD&A\nSales.\n{line}\n{LONG}\n{two}\nNone.\nItem 1A. Risk Factors\n{LONG}\nItem 6. Exhibits\nList."
    assert no_s2(text, "10-Q") == [("2", f"Sales.\n{line}\n{LONG.strip()}"), ("1A", LONG.strip())]


@pytest.mark.parametrize(("own", "warned"), [("", True), ("x" * 19, True), ("x" * 20, False), ("None.", False), ("NONE", False),
                                             ("Not applicable.", False), ("Not applicable.\n14", False), ("Not required.", False), ("Nothing.", True)])
def test_s2_a_section_with_almost_no_text_gives_a_warning(own, warned):
    # "Item 7." and "Item 7A." on 2 lines, then one text for both.
    text = f"Item 7. MD&A\n{own}\nItem 7A. Market Risk\n{LONG}\nItem 8. Statements\nN."
    assert split(text) == ([("7", own), ("7A", LONG.strip())], [f"S2 {ACC}: look at Item 7: only {len(own)} characters"] * warned)


def test_s2_items_only_in_the_table_of_contents_give_a_warning_for_each_section():
    text = f"Item 1. Business 3\nItem 1A. Risk Factors 9\nItem 2. Properties 20\nBusiness\n{LONG}\nRisk Factors\n{LONG}"
    assert split(text)[1] == [f"S2 {ACC}: look at Item {i}: only 0 characters" for i in ("1", "1A")]


def test_s2_a_section_that_ends_at_a_line_that_can_be_a_sentence_gives_a_warning():
    sales = "Sales grew in each region."
    line = "Part II Item 8 of this report has more."
    text = f"Item 7. MD&A\n{sales}\n{line}\nCosts grew.\nItem 8. Statements\nN."
    assert split(text) == ([("7", sales)], [part_end(line, "Item 7")])
    ends = "it ends at a line that starts with 'Signature', and an item comes after it"
    text = text.replace(line, "Signature and Select brand sales grew.")
    assert split(text) == ([("7", sales)], [f"S2 {ACC}: look at Item 7: {ends}"])
    # Part I has no item after the line, but Part II comes after it.
    text = f"{HEAD}Item 2. MD&A\n{sales}\nSignature and Select brand sales grew.\nPart II\nItem 1A. Risk\n{LONG}\nSIGNATURES\nSigned."
    assert split(text, "10-Q") == ([("2", sales), ("1A", LONG.strip())], [f"S2 {ACC}: look at Part I Item 2: {ends}"])


@pytest.mark.parametrize("line", ["Part II, Items 1 to 6", "Part II of the report"])
def test_s4_a_part_with_no_clear_heading_starts_at_the_line_that_there_is(line):
    text = f"Part I\nItem 2. MD&A\n{LONG}\n{line}\nItem 1A. Risk Factors\n{LONG}\nItem 6. Exhibits\nList."
    assert split(text, "10-Q") == ([("2", LONG.strip()), ("1A", LONG.strip())], [part_end(line)])


@pytest.mark.parametrize("heading", ["Item {}, {}", "Item {}; {}", 'Item {}. "{}"', "Item {} “{}”", "item {} {}"])
def test_s1_a_line_with_only_the_title_of_a_clear_heading_is_a_heading(heading):
    titles = {"1": "Business", "1A": "Risk Factors", "1B": "Staff Comments", "2": "Properties"}
    contents = "".join(f"Item {i}. {t} {n}\n" for n, (i, t) in enumerate(titles.items(), 3))  # with a page number
    title = (lambda t: t.lower()) if heading.startswith("item") else (lambda t: t)
    body = "".join(f"{heading.format(i, title(t))}\n{LONG}\n" for i, t in titles.items())
    assert no_s2(contents + body + "SIGNATURES") == [("1", LONG.strip()), ("1A", LONG.strip())]


def test_s1_a_heading_in_capital_letters_can_have_a_comma_or_a_quoted_title():
    text = f'Item 1. Business\n{LONG}\nITEM 1A, RISK FACTORS\n{LONG}\nITEM 2. "PROPERTIES"\nPlants.'
    assert no_s2(text) == [("1", LONG.strip()), ("1A", LONG.strip())]


@pytest.mark.parametrize(("line", "item"), [('Item 1B. "Staff Comments"', "1B"), ("Item 1B, Staff Comments", "1B")])
def test_s2_a_line_of_another_item_with_a_comma_or_a_quoted_title_gives_a_warning(line, item):
    text = f"Item 1. Business\n{LONG}\nItem 1A. Risk Factors\n{LONG}\n{line}\nNone.\nItem 2. Properties\nPlants."
    assert split(text)[1] == [f"S2 {ACC}: look at Item 1A: the section holds the line {line!r}: a sentence, or the "
                              f"heading of Item {item}"]


def test_s2_a_marked_line_of_the_same_item_or_of_an_item_of_the_10k_gives_no_warning():
    no_s2(f'Item 1A. Risk Factors\n{LONG}\nItem 1A, "Risk" says more.\nItem 2. Properties\nPlants.')
    no_s2(f"{HEAD}Item 2. MD&A\nSales grew in each region.\nItem 7A, “Market Risk” of the 10-K.\nPart II\nItem 1A. Risk\nNo change of the risks.", "10-Q")


def test_s4_a_line_of_a_sentence_with_a_part_is_not_a_part():
    text = f"{HEAD}Item 2. MD&A\nSales grew in each region.\nPart II\nItem 1A. Risk\nSee\nPart I, Item 2 of this report.\nItem 6. Exhibits\nNone."
    assert no_s2(text, "10-Q") == [("2", "Sales grew in each region."), ("1A", "See\nPart I, Item 2 of this report.")]
    # The only line of the part has a comma: it is the heading.
    assert no_s2(text.replace("Part II\n", "Part II, Other\n"), "10-Q")[1][0] == "1A"


def test_s2_the_section_that_holds_the_heading_of_another_item_gives_the_warning():
    # The order 1, 7, 1A, 8: no chain can hold both 7 and 1A.
    text = f"Item 1. Business\n{LONG}\nItem 7. MD&A\nSales.{LONG}\nItem 1A. Risk\n{LONG * 2}\nItem 2. Land\nN.\nItem 8. Numbers\nN."
    rows, texts = split(text)
    assert [i for i, _ in rows] == ["1", "1A"]
    assert texts == [f"S2 {ACC}: look at Item 1: the section holds a heading of Item 7"]
    with pytest.warns(UserWarning, match=r"no heading for Item 1C, Item 7 that the function can use \(some lines start "
                                         r"with it\), Item 7A$"):
        _run(_row(url=STORED.replace("aapl-20260926.htm", "x.txt")), text)


def test_s2_two_headings_of_the_next_item_with_different_titles_give_a_warning():
    text = f"Item 7. MD&A\n{LONG}\nItem 7A. The rates are high\n{LONG}\nItem 7A. Market Risk\nNone.\nItem 8. Statements\nN."
    same = "2 headings with different titles for Item 7A"
    assert split(text)[1] == [f"S2 {ACC}: look at Item 7: {same}", f"S2 {ACC}: look at Item 7A: {same}"]
    # A page header can have a part of the title, or no title.
    for title in ("Market", "Market Risk of Us", "(continued)", "MARKET RISK - Continued"):
        no_s2(text.replace("The rates are high", title))


def test_s2_an_earlier_heading_of_the_item_with_much_text_gives_a_warning():
    text = f"Item 6. Data\nD.\nItem 7. MD&A\n{LONG}\nItem 8. See this\nItem 7. MD&A\n{LONG * 2}\nItem 8. Statements\nN."
    rows, texts = split(text)
    assert rows == [("7", (LONG * 2).strip())]
    assert texts == [f"S2 {ACC}: look at Item 7: an earlier heading of this item has 4402 characters after it"]
    no_s2(text.replace(f"{LONG}\nItem 8. See", "Short.\nItem 8. See"))


def test_s2_an_item_that_no_line_names_gives_a_warning():
    missing = f"S2 {ACC}: look at Item 7A: no heading in the body for Item 8: its text can be at the end of this section"
    text = f"Item 7. MD&A\nSales grew in each region.\nItem 7A. Market Risk\nRates.\n{LONG}\n"
    assert split(f"{text}Item 9. Changes\nNone.")[1] == [missing] == split(text)[1]
    no_s2(f"{text}SIGNATURES\nSigned.")  # an amendment with these items only
    assert split(f"{text}SIGNATURES\nSigned.\nItem 9. Changes\nNone.")[1] == [missing]  # more items follow


@pytest.mark.parametrize(("line", "ends"), [("SIGNATURES", True), ("Signature Page", True), ("Signature:", True),
                                            ("Signatures 45", True), ("SIGNATURES OF REGISTRANT", True),
                                            ("Signature(s)", True), ("SIGNATURES Pursuant to the law", True),
                                            ("SIGNATURE AND CERTIFICATION", True), ("Signature Bank is our bank.", False),
                                            ("SIGNATURE BANK", False), ("signatures of the officers", False)])
def test_a_section_ends_at_the_signature_line_and_not_at_a_name(line, ends):
    rows = split(f"Item 7A. Market Risk\nRates.\n{line}\nMore.")[0]
    assert rows == [("7A", "Rates." if ends else f"Rates.\n{line}\nMore.")]


def test_s1_the_item_letter_can_be_on_the_next_line():
    assert split("Item 1. Business\nWe sell phones and PCs.\nItem 1\nA. Risk Factors.\nThe risks are the same.\nItem 2. Properties\nNone.") == (
        [("1", "We sell phones and PCs."), ("1A", "The risks are the same.")], [])
    # "A" with no point is the first word of the text.
    assert split("Item 1\nA company that sells.\nItem 2. Properties\nNone.")[0] == [("1", "")]


def test_s1_a_10q_part_has_only_its_own_items():
    # The body has no "Part I" line, thus the last one is in the table of contents. After it come Part II items.
    contents = "Part I\nItem 1. Statements\nItem 2. MD&A\n27\nPart II\nItem 1A. Risk Factors\n30\nItem 6. Exhibits"
    body = (f"{LONG * 2}\nItem 2. MD&A\nSales grew.\nItem 7A of our Form 10-K has more.\nThe end.\nItem 3. Market Risk\n"
            "None.\nPart II\nItem 1A. Risk Factors\nNo change.\nItem 6. Exhibits\nNone.")
    assert split(f"{contents}\n{body}", "10-Q")[0] == [
        ("2", "Sales grew.\nItem 7A of our Form 10-K has more.\nThe end."), ("1A", "No change.")]


def test_s2_a_next_item_with_no_heading_in_the_body_gives_a_warning():
    contents = "Item 7. MD&A\nItem 7A. Market Risk\nItem 8. Statements\nItem 9. Changes\n"
    rows, texts = split(f"{contents}Item 7. MD&A\nSales grew in each region.\nItem 7A. Market Risk\nRates.\n{LONG}\nItem 9. Changes\nNone.")
    assert [i for i, _ in rows] == ["7", "7A"]
    assert texts == [f"S2 {ACC}: look at Item 7A: no heading in the body for Item 8: its text can be at the end of this "
                     "section"]


@pytest.mark.parametrize(("chars", "warns"), [(2_023, False), (2_024, True)])  # with the 2 line ends: 2,025 and 2,026
def test_s2_another_heading_of_the_item_with_much_more_text_gives_a_warning(chars, warns):
    # Item 7 stands before Item 1A here: the order of the form cannot hold both.
    big, risks, short = "x" * chars, "y" * 9_000, "z" * 25
    text = f"Item 7. MD&A\n{big}\nItem 1A. Risk Factors\n{risks}\nItem 2. Properties\nItem 7. MD&A\n{short}\nItem 8. Statements\nNumbers."
    rows, texts = split(text)
    assert rows == [("1A", risks), ("7", short)]
    assert texts == [f"S2 {ACC}: look at Item 7: 25 characters, and another heading of this item has 2026"] * warns


def test_a_full_submission_gives_the_first_document_and_its_own_ex_13(db, sec):
    db[1][0] = _row(url=STORED.replace("aapl-20260926.htm", ""))
    whole = (f"<SEC-DOCUMENT>x\n<DOCUMENT>\n<TYPE>10-K\n<SEQUENCE>1\n<TEXT>\nItem 1. Business\nWe sell.\nItem 7. MD&A\n"
             "Pages 20-30 of the Annual Report are incorporated herein by reference.\nItem 8. Statements\n</TEXT>\n"
             f"</DOCUMENT>\n<DOCUMENT>\n<TYPE>EX-10\n<TEXT>\nItem 1. Definitions\n{LONG}\n</TEXT>\n</DOCUMENT>\n"
             "<DOCUMENT>\n<TYPE>EX-13\n<SEQUENCE>3\n<TEXT>\nSales grew <1 %.\n</TEXT>\n</DOCUMENT>\n"
             "<DOCUMENT>\n<TYPE>EX-13.2\n<SEQUENCE>4\n<FILENAME>e.htm\n<DESCRIPTION>AR\n<TEXT>\n<p>Rates <b>rose</b>.</p>\n"
             "</TEXT>\n</DOCUMENT>\n<DOCUMENT>\n<TYPE>EX-27\n<TEXT>\n5\n</TEXT>\n</DOCUMENT>\n")
    sec.answers[f"{FOLDER}/{ACC}.txt"] = [(200, {}, whole.encode())]
    assert [(r.item, r.text) for r in report(sections=["1", "7"])] == [
        ("1", "We sell."), ("7", "Sales grew <1 %.\nRates rose.")]
    assert len(sec.calls) == 1  # the EX-13 is in the same file


FIRST = b"<DOCUMENT>\n<TYPE>10-K\n<TEXT>\nThe report.\n</TEXT>\n</DOCUMENT>\n"  # of a full submission text


def test_s3_a_filing_with_no_header_page_takes_the_ex_13_of_the_full_submission(db, sec):
    sec.answers[MAIN] = [(200, {}, REFERENCE)]
    sec.answers[HDR] = [(404, {}, b"")]
    sec.answers[f"{FOLDER}/{ACC}.txt"] = [(200, {}, FIRST + b"<DOCUMENT>\n<TYPE>EX-13\n<TEXT>\nSales grew.\n</TEXT>\n")]
    assert [r.text for r in report(sections=["7"])] == ["Sales grew."]
    sec.answers[f"{FOLDER}/{ACC}.txt"] = [(200, {}, FIRST + b"<DOCUMENT>\n<TYPE>EX-10\n<TEXT>\nA lease.\n</TEXT>\n")]
    sec.answers[MAIN], sec.answers[HDR] = [(200, {}, REFERENCE)], [(404, {}, b"")]
    _sec.clear_sec_cache()
    with pytest.raises(ValueError, match=f"S3 {ACC}: an item refers to Exhibit 13, and the filing has no EX-13"):
        report(sections=["7"])


def test_s3_an_item_that_only_names_exhibit_13_is_the_text_itself(db, sec):
    sec.answers[MAIN] = [(200, {}, b"<p>Item 7. MD&amp;A</p><p>Exhibit 13 has more charts.</p><p>Item 8. Statements</p>")]
    assert [r.text for r in report(sections=["7"])] == ["Exhibit 13 has more charts."] and len(sec.calls) == 1


def test_s3_an_annual_report_on_form_10k_is_not_an_exhibit(db, sec):
    note = b"The risks of our Annual Report on Form 10-K are incorporated by reference."
    sec.answers[MAIN] = [(200, {}, b"<p>Item 7. MD&amp;A</p><p>" + note + b"</p><p>Item 8. Statements</p>")]
    assert [r.text for r in report(sections=["7"])] == [note.decode()] and len(sec.calls) == 1


@pytest.mark.parametrize(("name", "own"), [
    ("this annual report", True), ("this\nAnnual Report", True), ("our Annual Report on Form 10-K", True),
    ("the annual report on this Form 10-K", True), ("the Annual Report", False), ("Exhibit 13 of this annual report", False)])
def test_s3_this_annual_report_is_the_report_itself_also_with_an_ex_13(name, own):
    note = f"The information in Item 7 of {name} is incorporated by reference."
    text = (f"<DOCUMENT>\n<TYPE>10-K\n<TEXT>\nItem 7A. Market Risk\n{note}\nItem 8. Statements\nN.\n</TEXT>\n</DOCUMENT>\n"
            "<DOCUMENT>\n<TYPE>EX-13\n<TEXT>\nThe whole report.\n</TEXT>\n</DOCUMENT>\n")
    assert split(text)[0] == [("7A", note if own else "The whole report.")]


def test_s3_a_damaged_ex_13_with_many_file_names_takes_no_long_time():
    start = time.monotonic()
    assert sections._own_ex13("<TYPE>EX-13\n" + "<FILENAME>a.htm\n" * 24, ACC) == ""  # 18 lines took 7 s, and 2 more lines 4 times more
    assert time.monotonic() - start < 2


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
                                          ((404, {}, b""), "SEC has no filing header and no full submission text")])
def test_s3_no_ex_13_raises_with_the_accession(db, sec, header, error):
    sec.answers[MAIN] = [(200, {}, REFERENCE)]
    sec.answers[HDR] = [header]
    sec.answers[f"{FOLDER}/{ACC}.txt"] = [(404, {}, b"")]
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
