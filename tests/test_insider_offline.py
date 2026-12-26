"""usa_insider_trades(): the index (filings.filings for Forms 4 and 4/A, the SEC filing list for Forms 3 and 5), one row
for each line, and the rules I1-I3 of reports/functions_onDemand_2026-12-18/PLAN.md, section 3. The database and the
SEC transport are faked (conftest.py): no test sends a call to SEC or reads prod.

The Form 4 is the real AMD filing 0000002488-26-000145 (tests/fixtures/sec/form345). HAND-MADE, not SEC files: the
Form 3 and the Form 5 are that XML with another document type (the Form 3 also with no tables), and the SEC filing
list of AMD holds only these 2 rows and one Form 4 row."""
import asyncio
import datetime as dt
import json
import time
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import usa_filings, usa_industry, insider
from arora_data.frames import to_df

FX = Path(__file__).parent / "fixtures" / "sec" / "form345"
AMD = "0000002488-26-000145"
FORM3, FORM5 = "0000002488-26-000150", "0000002488-26-000151"
STORED = "https://www.sec.gov/Archives/edgar/data/0000002488/000000248826000145/xslF345X05/wk-form4_1755.xml"
RAW = "https://www.sec.gov/Archives/edgar/data/2488/000000248826000145/wk-form4_1755.xml"
TOP = "https://data.sec.gov/submissions/CIK0000002488.json"
NEW, OLD = "0000002488", "0001449649"
TOP_OLD = "https://data.sec.gov/submissions/CIK0001449649.json"
OLD3, OLD5, OLD5_LATE = "0001449649-26-000003", "0001449649-26-000005", "0001449649-26-000020"
RAW3 = "https://www.sec.gov/Archives/edgar/data/2488/000000248826000150/form3.xml"
RAW5 = "https://www.sec.gov/Archives/edgar/data/2488/000000248826000151/form5.xml"
TEXT = (FX / f"{AMD}.xml").read_text(encoding="utf-8")
START, END = dt.date(2026, 8, 1), dt.date(2026, 8, 31)


def _form3() -> str:
    text = TEXT.replace("<documentType>4</documentType>", "<documentType>3</documentType>")
    for table in ("nonDerivativeTable", "derivativeTable"):
        text = text[:text.index(f"<{table}>")] + text[text.index(f"</{table}>") + len(f"</{table}>"):]
    return text


def _row(**change: object) -> dict:
    return {"ticker": "AMD", "cik": "0000002488", "form": "4", "filed_date": dt.date(2026, 8, 18), "period_of_report":
            dt.date(2026, 8, 14), "accession_number": AMD, "url": STORED, "items": None, "acceptance_datetime": None,
            "is_xbrl": False, "size_bytes": 23143, **change}


@pytest.fixture
def db(monkeypatch, sec):
    """AMD: one stored Form 4. The SEC filing list holds a Form 3, a Form 4 and a Form 5."""
    reads: list[tuple] = []
    stored = [_row()]

    async def company(ticker):
        reads.append(("industry", ticker))
        if ticker.strip().upper() != "AMD":
            raise ValueError(f"no company in filings.sec_companies or filings.filings has the ticker {ticker!r}")
        return usa_industry.CompanyIndustry(ticker="AMD", cik="0000002488", name="ADVANCED MICRO DEVICES INC",
                                        sic_code="3674", industry_title=None, office=None, note=None)

    async def rows(ticker, start, end, forms):
        reads.append(("filings", ticker, start, end, forms))
        return [dict(r) for r in stored if r["ticker"] == ticker and start <= r["filed_date"] <= end
                and (forms is None or r["form"] in forms)]

    async def ciks(ticker):
        reads.append(("ciks", ticker))
        days = {}
        for r in stored:
            days.setdefault(r["cik"], []).append(r["filed_date"])
        return {cik: (min(of), max(of)) for cik, of in days.items()}

    monkeypatch.setattr(usa_industry, "usa_industry", company)
    monkeypatch.setattr(usa_filings, "_filings", rows)
    monkeypatch.setattr(usa_filings, "_ciks", ciks)
    recent = {"accessionNumber": [FORM5, AMD, FORM3], "form": ["5", "4", "3"],
              "filingDate": ["2026-08-21", "2026-08-18", "2026-08-20"], "reportDate": ["2026-08-14"] * 3,
              "primaryDocument": ["xslF345X05/form5.xml", "xslF345X05/wk-form4_1755.xml", "xslF345X02/form3.xml"]}
    sec.answers[TOP] = [(200, {}, json.dumps({"cik": "2488", "filings": {"recent": recent, "files": []}}).encode())]
    sec.answers[RAW] = [(200, {}, TEXT.encode())]
    sec.answers[RAW3] = [(200, {}, _form3().encode())]
    sec.answers[RAW5] = [(200, {}, TEXT.replace("<documentType>4</documentType>", "<documentType>5</documentType>").encode())]
    monkeypatch.setattr(insider, "today_et", lambda: dt.date(2026, 12, 18))
    monkeypatch.setattr("arora_data._sec.today_et", lambda: dt.date(2026, 12, 18))
    return reads, stored


def _sec_list(sec, cik, *filings):
    """The SEC filing list of one CIK: (accession, form, filing date) of each filing."""
    recent = {"accessionNumber": [f[0] for f in filings], "form": [f[1] for f in filings],
              "filingDate": [f[2] for f in filings], "reportDate": ["2026-08-03"] * len(filings),
              "primaryDocument": ["xslF345X05/doc.xml"] * len(filings)}
    body = json.dumps({"cik": str(int(cik)), "filings": {"recent": recent, "files": []}}).encode()
    sec.answers[f"https://data.sec.gov/submissions/CIK{cik}.json"] = [(200, {}, body)]


@pytest.fixture
def old_cik(db, sec):
    """AMD with a change of CIK. The last stored filing of the old CIK is a Form 4 of 2026-08-05. The SEC filing list of
    the old CIK holds a Form 3 of the day before, a Form 5 of that day and a Form 5 of 2026-08-20."""
    db[1].append(_row(cik=OLD, accession_number="0001449649-26-000004", filed_date=dt.date(2026, 8, 5)))
    _sec_list(sec, OLD, (OLD5_LATE, "5", "2026-08-20"), (OLD5, "5", "2026-08-05"), (OLD3, "3", "2026-08-04"))
    sec.answers[f"https://www.sec.gov/Archives/edgar/data/1449649/{OLD3.replace('-', '')}/doc.xml"] = sec.answers[RAW3]
    return sec


def trades(ticker="AMD", start=START, end=END, form=None):
    return asyncio.run(insider.usa_insider_trades(ticker, start, end, form))


def test_a_form_4_gives_one_row_for_each_line_with_its_owner_and_footnote_texts(db, sec):
    rows = trades(form="4")
    assert [c[0] for c in sec.calls] == [RAW]
    assert [(r.kind, r.line_no) for r in rows] == [  # the order of the parser: Table I, then Table II
        *(("nonderiv_trans", n) for n in range(1, 6)), ("nonderiv_holding", 1), ("nonderiv_holding", 2),
        *(("deriv_trans", n) for n in range(1, 6))]
    first = rows[0]
    assert (first.ticker, first.accession_number, first.form, first.filed_date, first.period_of_report) == (
        "AMD", AMD, "4", dt.date(2026, 8, 18), dt.date(2026, 8, 14))
    assert (first.issuer_cik, first.issuer_name, first.issuer_symbol, first.as_owner, first.aff10b5one) == (
        "0000002488", "ADVANCED MICRO DEVICES INC", "AMD", False, True)
    assert [(o.cik, o.is_officer) for o in first.owners] == [("0001449649", True)]
    assert (first.trans_code, first.shares, first.price, first.acquired_disposed) == (
        "M", Decimal("7369"), Decimal("84.85"), "A")
    assert list(first.footnotes) == ["shares"]
    assert first.footnotes["shares"][0].startswith("The stock option exercise reported in this Form 4")
    assert db[0] == [("industry", "AMD"), ("ciks", "AMD"), ("filings", "AMD", START, END, ["4"])]


def test_forms_3_and_5_come_from_the_sec_filing_list_oldest_first(db, sec):
    db[1][0] = _row(filed_date=dt.date(2026, 8, 25))  # filed after the Form 3 and the Form 5 of the SEC list
    rows = trades()
    assert [(r.form, r.filed_date) for r in rows][::6] == [("3", dt.date(2026, 8, 20)), ("5", dt.date(2026, 8, 21)),
                                                           ("5", dt.date(2026, 8, 21)), ("4", dt.date(2026, 8, 25)),
                                                           ("4", dt.date(2026, 8, 25))]
    assert sorted(c[0] for c in sec.calls) == sorted([RAW, TOP, RAW3, RAW5])
    form3 = next(r for r in rows if r.form == "3")
    assert (form3.kind, form3.line_no, form3.shares) == (None, None, None)  # a filing with no lines stays visible
    assert len(form3.footnotes["filing"]) == 12  # footnotes that no line uses: under "filing", not lost


def test_form_3_reads_no_stored_form_4(db, sec):
    rows = trades(form=" 3 ")
    assert {r.form for r in rows} == {"3"}
    assert db[0] == [("industry", "AMD"), ("ciks", "AMD")]
    assert [c[0] for c in sec.calls] == [TOP, RAW3]  # 1 CIK: 1 SEC filing list


def test_form_4_a_in_lower_case_and_a_bad_form(db):
    assert trades(form="4/a") == []
    with pytest.raises(ValueError, match="form '10-K'"):
        trades(form="10-K")


def test_an_unknown_ticker_raises(db):
    with pytest.raises(ValueError, match="ZZZZ9"):
        trades("ZZZZ9")


def test_i1_the_ticker_cik_as_a_reporting_owner(db):
    db[1][0] = _row(cik="0001449649")
    assert {r.as_owner for r in trades(form="4")} == {True}


def _index(start=START, end=END, *forms):
    return [(cik, acc) for cik, acc, _, _ in asyncio.run(insider._index("AMD", NEW, start, end, frozenset(forms)))]


def test_forms_3_and_5_come_from_the_old_cik_too_with_and_without_a_form(old_cik):
    everything = _index(START, END, "3", "3/A", "4", "4/A", "5", "5/A")
    assert _index(START, END, "3") == [e for e in everything if e[1] in (OLD3, FORM3)] == [(OLD, OLD3), (NEW, FORM3)]
    assert _index(START, END, "5") == [e for e in everything if e[1] in (OLD5, FORM5)] == [(OLD, OLD5), (NEW, FORM5)]
    assert {TOP, TOP_OLD} == {c[0] for c in old_cik.calls}


def test_the_old_cik_is_found_when_the_range_holds_no_stored_filing_of_it(old_cik):
    assert _index(START, dt.date(2026, 8, 4), "3", "5") == [(OLD, OLD3)]  # the end of the range counts for it too


def test_the_old_cik_does_not_count_from_the_first_stored_filing_of_the_next_cik(old_cik):
    """From that day its filings are not of this ticker: another company can have the ticker now (as SATS)."""
    last = dt.date(2026, 8, 5)
    assert _index(last, last, "3", "5") == [(OLD, OLD5)]
    assert (OLD, OLD5_LATE) not in _index(START, END, "3", "5")


def test_the_old_cik_counts_to_the_day_before_the_first_stored_filing_of_the_next_cik(old_cik):
    """The first stored filing of the new CIK is of 2026-08-18. A filing in the gap between the 2 CIKs is not lost."""
    _sec_list(old_cik, OLD, (OLD5_LATE, "5", "2026-08-18"), (OLD3, "3", "2026-08-17"))
    assert _index(START, END, "3", "5") == [(OLD, OLD3), (NEW, FORM3), (NEW, FORM5)]


def test_three_ciks_one_after_the_other_each_count_to_the_next_one(db, sec):
    """A to 08-05, B from 08-08 to 08-10, the CIK of the ticker from 08-18."""
    a, b = "0000000001", "0009999999"
    db[1][:0] = [_row(cik=c, accession_number=f"{c}-26-00000{n}", filed_date=dt.date(2026, 8, day))
                 for c, n, day in ((b, 1, 10), (a, 1, 5), (b, 2, 8))]
    for cik in (a, b):
        _sec_list(sec, cik, *((f"{cik}-26-0001{day:02}", "3", f"2026-08-{day:02}") for day in (18, 17, 8, 7)))
    assert _index(START, dt.date(2026, 8, 18), "3") == [
        (a, f"{a}-26-000107"), (b, f"{b}-26-000107"), (b, f"{b}-26-000108"), (b, f"{b}-26-000117")]


def test_an_old_cik_with_no_next_cik_counts_to_its_last_stored_filing(db, sec):
    """The CIK of the ticker has no stored filing: nothing says when the ticker changed."""
    db[1][:] = [_row(cik=OLD, accession_number="0001449649-26-000004", filed_date=dt.date(2026, 8, 5))]
    _sec_list(sec, OLD, (OLD5_LATE, "5", "2026-08-06"), (OLD5, "5", "2026-08-05"))
    assert _index(START, END, "5") == [(OLD, OLD5), (NEW, FORM5)]


def test_a_range_after_the_last_day_of_the_old_cik_sends_no_sec_call_for_it(old_cik):
    assert _index(dt.date(2026, 8, 18), END, "3", "5") == [(NEW, FORM3), (NEW, FORM5)]
    assert TOP_OLD not in {c[0] for c in old_cik.calls}


@pytest.mark.parametrize(("today", "given"), [(dt.date(2026, 11, 3), True), (dt.date(2026, 11, 4), False)])
def test_another_cik_with_a_stored_filing_in_the_last_90_days_is_active_and_has_no_last_day(old_cik, monkeypatch, today, given):
    monkeypatch.setattr(insider, "today_et", lambda: today)
    assert ((OLD, OLD5_LATE) in _index(START, END, "5")) is given


def test_a_filing_in_the_lists_of_two_ciks_comes_once_from_the_cik_of_the_ticker(db, sec):
    low = "0000000001"  # sorts before the CIK of the ticker
    db[1].append(_row(cik=low, accession_number="0000000001-26-000004", filed_date=dt.date(2026, 8, 30)))
    _sec_list(sec, low, (FORM3, "3", "2026-08-20"), (FORM5, "5", "2026-08-21"))
    assert _index(START, END, "3", "5") == [(NEW, FORM3), (NEW, FORM5)]


def test_form_3_of_the_old_cik_gives_its_rows(old_cik):
    assert [(r.filed_date, r.form) for r in trades(end=dt.date(2026, 8, 4), form="3")] == [(dt.date(2026, 8, 4), "3")]


def test_a_ticker_with_no_stored_filing_raises_when_form_4_is_asked(db, sec):
    db[1].clear()
    for form in (None, "4", "4/A"):
        with pytest.raises(ValueError, match="no filing of AMD, thus Forms 4 and 4/A .* form='3', '3/A', '5' or '5/A'"):
            trades(form=form)
    assert sec.calls == []
    assert {r.form for r in trades(form="3")} == {"3"}


def test_i1_a_cik_that_is_neither_issuer_nor_owner_raises(db):
    db[1][0] = _row(cik="0000000001")
    with pytest.raises(ValueError, match=f"I1 {AMD}"):
        trades(form="4")


def test_i2_a_filing_with_no_xml_raises_before_any_sec_call(db, sec):
    db[1][:] = [_row(accession_number="0000002488-03-000001", filed_date=dt.date(2026, 8, 2),
                     url="https://www.sec.gov/Archives/edgar/data/0000002488/000000248803000001/0000002488-03-000001.txt"),
                _row(accession_number="0000002488-03-000002", filed_date=dt.date(2026, 8, 3),
                     url="https://www.sec.gov/Archives/edgar/data/0000002488/000000248803000002/x.htm"), _row()]
    with pytest.raises(ValueError, match="I2: 2 filings .* 0000002488-03-000001"):
        trades(form="4")
    assert sec.calls == []


def test_i3_the_url_of_another_accession_raises(db, sec):
    db[1][0] = _row(url=STORED.replace("000000248826000145", "000000248826000146"))
    with pytest.raises(ValueError, match=f"I3 {AMD}"):
        trades(form="4")
    assert sec.calls == []


def test_a_refused_filing_raises_for_the_whole_call_and_is_not_cached(db, sec):
    sec.answers[RAW] = [(200, {}, TEXT.replace("<transactionCode>M<", "<transactionCode>Q<", 1).encode()),
                        (200, {}, TEXT.encode())]
    with pytest.raises(ValueError, match=f"C8 {AMD}: transaction code 'Q'"):
        trades(form="4")
    assert len(trades(form="4")) == 12
    assert len(trades(form="4")) == 12
    assert [c[0] for c in sec.calls] == [RAW, RAW]


def test_a_refusal_starts_no_more_sec_calls(db, sec, monkeypatch):
    """12 filings: the first is refused after 0.1 s, while 3 others are open. No call starts after the refusal."""
    others = [f"0000002488-26-0001{n:02d}" for n in range(60, 71)]
    db[1][:] = [_row(), *(_row(accession_number=a, filed_date=dt.date(2026, 8, 19),
                               url=STORED.replace("000000248826000145", a.replace("-", ""))) for a in others)]
    starts: list[float] = []

    def fetch(url, user_agent):
        starts.append(time.monotonic())
        time.sleep(0.1 if url == RAW else 0.3)
        if url == RAW:
            return 200, {}, TEXT.replace("<transactionCode>M<", "<transactionCode>Q<", 1).encode()
        return 200, {}, TEXT.encode()

    monkeypatch.setattr("arora_data._sec._fetch", fetch)

    async def run():
        with pytest.raises(ValueError, match="C8"):
            await insider.usa_insider_trades("AMD", START, END, "4")
        refused = time.monotonic()
        await asyncio.sleep(0.5)  # the open calls end; a call that waits would start now
        return refused

    refused = asyncio.run(run())
    assert len(starts) == 4  # the refused filing and the 3 open calls
    assert [t for t in starts if t > refused] == []


def test_the_dates_default_to_today_and_must_be_in_order(db):
    assert asyncio.run(insider.usa_insider_trades("AMD", START, form="4"))[0].filed_date == dt.date(2026, 8, 18)
    assert db[0][-1] == ("filings", "AMD", START, dt.date(2026, 12, 18), ["4"])  # end: today in US/Eastern
    with pytest.raises(ValueError):
        trades(start=END, end=START)


def test_to_df_keeps_the_owners_and_the_footnotes(db):
    df = to_df(trades(form="4"), insider.InsiderTrade)
    assert df.height == 12
    assert df["owners"][0].to_list()[0]["cik"] == "0001449649"
    assert df["footnotes"][0] == {"shares": [trades(form="4")[0].footnotes["shares"][0]]}
