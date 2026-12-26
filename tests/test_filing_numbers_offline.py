"""usa_filing_numbers(): one row for each value of the SEC companyfacts JSON of one company, and the rules X1-X6 of
reports/functions_onDemand_2026-12-18/PLAN.md, section 3. The database and the SEC transport are faked (conftest.py):
no test sends a call to SEC or reads prod.

Fixture: tests/fixtures/sec/companyfacts/CIK0001563190.json.gz is the real SEC companyfacts JSON of COMPASS, INC.
(COMP), as SEC sent it on 2026-12-18 04:31 ET to the Coverage sample (reports/coverage_2026-12-18, fetch_samples.py),
byte for byte, gzipped. Coverage counted 7,547 facts in it (samples.txt). The other cases are edits of that file.
"""
import asyncio
import copy
import datetime as dt
import gzip
import json
import warnings
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _readers, filing_numbers, forex, usa_industry
from arora_data.frames import to_df

FX = Path(__file__).parent / "fixtures" / "sec" / "companyfacts" / "CIK0001563190.json.gz"
WIRE = FX.read_bytes()
DATA = json.loads(gzip.decompress(WIRE))
URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK0001563190.json"
NEWEST = "0001628280-26-071000"  # the newest is_xbrl filing of COMP in the fake filings.filings


def _body(edit=None) -> tuple[int, dict, bytes]:
    data = copy.deepcopy(DATA)
    if edit:
        edit(data)
    return 200, {}, json.dumps(data).encode()


def _first(data: dict) -> dict:
    """The first fact of the file: dei EntityCommonStockSharesOutstanding, shares, 2021-05-10."""
    return data["facts"]["dei"]["EntityCommonStockSharesOutstanding"]["units"]["shares"][0]


@pytest.fixture
def db(monkeypatch, sec):
    reads: list[tuple] = []
    newest = [NEWEST]

    async def company(ticker):
        reads.append(("industry", ticker))
        if ticker.strip().upper() != "COMP":
            raise ValueError(f"no company in filings.sec_companies or filings.filings has the ticker {ticker!r}")
        return usa_industry.CompanyIndustry(ticker="COMP", cik="0001563190", name="COMPASS, INC.", sic_code="6531",
                                        industry_title=None, office=None, note=None)

    async def newest_xbrl(ticker, cik):
        reads.append(("newest", ticker, cik))
        return newest[0]

    monkeypatch.setattr(usa_industry, "usa_industry", company)
    monkeypatch.setattr(filing_numbers, "_newest_xbrl", newest_xbrl)
    monkeypatch.setattr(filing_numbers, "today_et", lambda: dt.date(2026, 12, 19))
    sec.answers[URL] = [(200, {"content-encoding": "gzip"}, WIRE)]
    return reads, newest


def usa_filing_numbers(ticker="COMP", tag=None, taxonomy=None):
    return asyncio.run(filing_numbers.usa_filing_numbers(ticker, tag=tag, taxonomy=taxonomy))


def _refused(sec, edit) -> str:
    filing_numbers._sec.clear_sec_cache()  # a good file of an earlier call of the test is in the cache
    sec.answers[URL] = [_body(edit)]
    with pytest.raises(ValueError) as e:
        usa_filing_numbers()
    return str(e.value)


def test_one_row_for_each_value_of_the_file_with_one_sec_call(db, sec):
    rows = usa_filing_numbers()
    assert len(rows) == 7547  # Coverage samples.txt: COMP 7,547 facts
    assert [c[0] for c in sec.calls] == [URL]
    assert {r.taxonomy for r in rows} == {"dei", "us-gaap"}
    assert len({(r.taxonomy, r.tag) for r in rows}) == 342
    first = rows[0]
    assert first.model_dump() == {
        "ticker": "COMP", "cik": "0001563190", "taxonomy": "dei", "tag": "EntityCommonStockSharesOutstanding",
        "label": "Entity Common Stock, Shares Outstanding", "unit": "shares", "start": None,
        "end": dt.date(2021, 5, 10), "value": Decimal("393973089"), "accession_number": "0001193125-21-160693",
        "fiscal_year": 2021, "fiscal_period": "Q1", "form": "10-Q", "filed_date": dt.date(2021, 5, 13),
        "frame": "CY2021Q1I", "quote_value": None, "quote": None, "quote_date": None}
    assert db[0] == [("industry", "COMP"), ("newest", "COMP", "0001563190")]


def test_x1_values_are_exact_decimals_and_a_value_that_is_not_a_number_refuses(db, sec):
    par = usa_filing_numbers(tag="CommonStockParOrStatedValuePerShare")
    assert {type(r.value) for r in par} == {Decimal}
    assert par[0].value == Decimal("0.00001") and str(par[0].value) == "0.00001"  # not the float 1e-05
    for bad in ("12", None, True, [1]):
        def edit(d, bad=bad):
            _first(d)["val"] = bad
        assert _refused(sec, edit).startswith("X1 CIK 0001563190: dei EntityCommonStockSharesOutstanding")
    filing_numbers._sec.clear_sec_cache()
    sec.answers[URL] = [(200, {}, json.dumps(DATA).replace("393973089", "NaN", 1).encode())]
    with pytest.raises(ValueError, match="X1 CIK 0001563190"):
        usa_filing_numbers()


def test_x2_dates_and_start_none_only_when_the_file_has_no_start(db, sec):
    rows = usa_filing_numbers(tag="Revenues")
    assert {r.start is None for r in rows} == {False}
    assert usa_filing_numbers(tag="EntityCommonStockSharesOutstanding")[0].start is None
    for field, bad in (("end", "2021-02-30"), ("end", "20210510"), ("end", None), ("filed", "13-05-2021"),
                       ("filed", None), ("start", "2021-01-01T00:00:00"), ("start", 20210101)):
        def edit(d, field=field, bad=bad):
            _first(d)[field] = bad
        assert _refused(sec, edit).startswith("X2 CIK 0001563190: dei EntityCommonStockSharesOutstanding")


def test_x3_the_cik_of_the_file_is_the_cik_of_the_ticker(db, sec):
    def edit(d):
        d["cik"] = 320193
    assert _refused(sec, edit).startswith("X3 CIK 0001563190: the file is for CIK 320193")


def test_x4_the_accession_format_and_a_form(db, sec):
    for field, bad in (("accn", "0001193125-21-16069"), ("accn", "0001193125-21-1606930"),
                       ("accn", "000119312521160693"), ("form", ""),
                       ("form", None)):
        def edit(d, field=field, bad=bad):
            _first(d)[field] = bad
        assert _refused(sec, edit).startswith("X4 CIK 0001563190: dei EntityCommonStockSharesOutstanding")


@pytest.mark.parametrize(("field", "bad"), [("fy", 2021.5), ("fy", 2021.0), ("fy", True),
                                          ("fy", "2021"), ("fp", 1), ("frame", 5), ("label", ["x"])])
def test_x7_fiscal_year_period_frame_and_label_types_refuse_and_are_not_cached(db, sec, field, bad):
    def edit(d):
        if field == "label":
            d["facts"]["dei"]["EntityCommonStockSharesOutstanding"]["label"] = bad
        else:
            _first(d)[field] = bad
    assert _refused(sec, edit).startswith("X7 CIK 0001563190: dei EntityCommonStockSharesOutstanding")
    sec.answers[URL] = [(200, {}, json.dumps(DATA).encode())]
    assert len(usa_filing_numbers()) == 7547
    assert len(sec.calls) == 2  # the refused file was not cached


@pytest.mark.parametrize("body", [[], {"cik": 1563190}, {"cik": 1563190, "facts": []}, {"cik": 1563190, "facts": {}},
                                  {"cik": 1563190, "facts": {"dei": {"EntityPublicFloat": {"label": "x"}}}}])
def test_x3_a_file_with_no_facts_refuses(db, sec, body):
    sec.answers[URL] = [(200, {}, json.dumps(body).encode())]
    with pytest.raises(ValueError, match="X3 CIK 0001563190: the file has no facts"):
        usa_filing_numbers()


def test_x5_every_value_stays_also_2_in_one_accession(db, sec):
    """Real: the 10-Q 0001193125-21-242017 gives Revenues for 2020-06-30 twice (3 months and 6 months). Hand-made: a
    copy of one fact in the same accession (the 6 real files have none) also stays."""
    q2 = [r for r in usa_filing_numbers(tag="Revenues")
          if (r.accession_number, r.end) == ("0001193125-21-242017", dt.date(2020, 6, 30))]
    assert [(r.start, r.value, r.frame) for r in q2] == [(dt.date(2020, 1, 1), Decimal("1302000000"), None),
                                                        (dt.date(2020, 4, 1), Decimal("682100000"), "CY2020Q2")]

    def twice(d):
        units = d["facts"]["dei"]["EntityCommonStockSharesOutstanding"]["units"]["shares"]
        units.insert(1, dict(units[0]))
    sec.answers[URL] = [_body(twice)]
    db[1][0] = "0001628280-26-071001"  # a new key: the file is read again
    rows = usa_filing_numbers(tag="EntityCommonStockSharesOutstanding")
    assert rows[0] == rows[1]
    assert len(rows) == 1 + len(DATA["facts"]["dei"]["EntityCommonStockSharesOutstanding"]["units"]["shares"])


def test_x6_no_companyfacts_at_sec_raises(db, sec):
    sec.answers[URL] = [(404, {}, b"")]
    with pytest.raises(ValueError, match="X6: no XBRL facts at SEC for CIK 0001563190 \\(COMP\\)"):
        usa_filing_numbers()


def test_a_refused_file_is_not_cached(db, sec):
    def edit(d):
        _first(d)["val"] = "12"
    sec.answers[URL] = [_body(edit), (200, {}, json.dumps(DATA).encode())]
    with pytest.raises(ValueError, match="X1"):
        usa_filing_numbers()
    assert len(usa_filing_numbers()) == 7547
    assert len(usa_filing_numbers()) == 7547
    assert len(sec.calls) == 2


def test_the_cache_key_is_the_newest_xbrl_filing_then_today(db, sec):
    usa_filing_numbers()
    usa_filing_numbers(tag="Revenues")
    assert len(sec.calls) == 1  # the same newest filing: the cache
    folder = filing_numbers._sec.cache_dir() / "data.sec.gov/api/xbrl/companyfacts/CIK0001563190.json"
    assert [p.name for p in folder.iterdir()] == [f"{NEWEST}.gz"]
    db[1][0] = "0001628280-26-071001"  # a new 10-Q: SEC has new facts
    sec.answers[URL] = [(200, {}, json.dumps(DATA).encode())]
    usa_filing_numbers()
    assert len(sec.calls) == 2
    assert [p.name for p in folder.iterdir()] == ["0001628280-26-071001.gz"]  # the old file is removed
    db[1][0] = None  # no XBRL filing in filings.filings: the file is kept for the day
    sec.answers[URL] = [(200, {}, json.dumps(DATA).encode())]
    usa_filing_numbers()
    assert [p.name for p in folder.iterdir()] == ["2026-12-19.gz"]


def test_tag_and_taxonomy_filter_and_an_unknown_tag_raises(db, sec):
    revenues = usa_filing_numbers(tag="Revenues")
    assert len(revenues) == 75 and {r.tag for r in revenues} == {"Revenues"}
    assert {r.taxonomy for r in usa_filing_numbers(taxonomy="dei")} == {"dei"}
    with pytest.raises(ValueError, match="no fact of COMP with the tag 'Revenues' in the taxonomy 'dei'"):
        usa_filing_numbers(tag="Revenues", taxonomy="dei")
    with pytest.raises(ValueError, match="no fact of COMP with the tag 'revenues'"):
        usa_filing_numbers(tag="revenues")
    with pytest.raises(ValueError, match="no fact of COMP in the taxonomy 'ifrs-full'"):
        usa_filing_numbers(taxonomy="ifrs-full")
    assert len(sec.calls) == 1


def test_a_tag_with_no_label_gives_none(db):
    assert {r.label for r in usa_filing_numbers(tag="InterestExpenseNonoperating")} == {None}


def test_an_unknown_ticker_raises_before_any_sec_call(db, sec):
    with pytest.raises(ValueError, match="ZZZZ9"):
        usa_filing_numbers("ZZZZ9")
    assert sec.calls == []


def test_a_body_that_is_not_json_refuses(db, sec):
    sec.answers[URL] = [(200, {}, b"<html>busy</html>")]
    with pytest.raises(ValueError, match="CIK 0001563190: the companyfacts answer is not JSON"):
        usa_filing_numbers()


def test_to_df_gives_decimal_and_date_columns(db):
    df = to_df(usa_filing_numbers(tag="Revenues"), filing_numbers.FilingNumber)
    assert df.height == 75
    assert df.schema["value"].is_decimal() and str(df.schema["end"]) == "Date"


# The quote: made-up facts in a copy of the file. 1 EUR is 2 USD at the close of Friday 2026-02-27, and has no later rate.
FRI, SAT = dt.date(2026, 2, 27), "2026-02-28"


def _facts_with(sec, *units: tuple[str, str]) -> None:
    """The file with one tag "Made" that has one fact of 10.5 for each (unit, end)."""
    def edit(data):
        fact = {"end": SAT, "val": 10.5, "accn": NEWEST, "fy": 2026, "fp": "Q1", "form": "10-Q", "filed": "2026-04-30"}
        data["facts"] = {"us-gaap": {"Made": {"label": None, "units": {u: [{**fact, "end": end}] for u, end in units}}}}

    sec.answers[URL] = [_body(edit)]


@pytest.fixture
def fx(monkeypatch):
    async def pairs():
        return {"EURUSD"}

    async def prices(table, symbol, start, end):
        return [_readers.PriceBar(date=FRI, open=Decimal(9), high=Decimal(9), low=Decimal(2), close=Decimal(2), volume=None,
                                  vwap=None, currency=None)] if start <= FRI <= end else []

    monkeypatch.setattr(forex, "_stored", pairs)
    monkeypatch.setattr(_readers, "_read_prices", prices)


def quoted(quote):
    return asyncio.run(filing_numbers.usa_filing_numbers("COMP", quote=quote))


def test_a_quote_converts_the_amounts_at_the_close_of_end_and_keeps_the_filed_value(db, sec, fx):
    units = ["shares", "USD", "pure", "EUR/shares", "USD/warrant", "EUR", "USD/EUR"]
    _facts_with(sec, *((u, SAT) for u in units))
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # a unit that is no amount gives no warning
        rows, plain = quoted(" usd "), usa_filing_numbers()
    none, usd, eur = (None, None, None), (Decimal("10.5"), "USD", None), (Decimal(21), "USD", FRI)
    assert [(r.unit, (r.quote_value, r.quote, r.quote_date)) for r in rows] == list(
        zip(units, [none, usd, none, eur, none, eur, none], strict=True))
    new = {"quote_value", "quote", "quote_date"}
    assert [r.model_dump(exclude=new) for r in rows] == [r.model_dump(exclude=new) for r in plain]
    assert {r.value for r in rows} == {Decimal("10.5")} and {(r.quote_value, r.quote, r.quote_date) for r in plain} == {none}


def test_a_fact_with_no_rate_or_an_unknown_currency_has_no_quote_value_and_gives_a_warning(db, sec, fx):
    _facts_with(sec, ("EUR", "2026-03-31"), ("ZZZ", SAT))
    with pytest.warns(UserWarning) as caught:
        rows = quoted("USD")
    assert [str(w.message) for w in caught] == [
        "1 facts are in a unit that forex() cannot price: their quote_value are None",
        "1 facts have no USD rate in the 7 days up to their end: their quote_value are None"]
    assert [(r.value, r.quote_value, r.quote, r.quote_date) for r in rows] == [(Decimal("10.5"), None, "USD", None)] * 2


def test_the_quote_warning_points_at_the_caller_of_filing_numbers(db, sec, fx):
    _facts_with(sec, ("ZZZ", SAT))

    async def caller():
        return await filing_numbers.usa_filing_numbers("COMP", quote="USD")

    with pytest.warns(UserWarning) as caught:
        asyncio.run(caller())
    assert [w.filename for w in caught] == [__file__]


def test_a_bad_quote_raises_before_any_read(db, sec, fx):
    with pytest.raises(ValueError, match="or None for the stored values$"):
        quoted("XXX")
    assert db[0] == [] and sec.calls == []
