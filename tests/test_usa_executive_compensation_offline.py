"""usa_executive_compensation(): the ticker key, the year, the row fields, the SQL and the rule of one row for each
person and year, with the database faked. The rows are made up: FMP data is not published."""
import asyncio
import importlib
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, usa_industry, usa_executive_compensation


def selected(sql):
    """The output names of the SELECT list of sql."""
    select = sql.split("  FROM ")[0].removeprefix("\nSELECT ")
    return [c.split()[-1] for c in select.replace("\n", " ").split(",")]

ROW = {"ticker": "ZZTA", "cik": "0000000001", "company_name": "Made-Up Alpha", "year": 2025,
       "name_and_position": "A. Person :: Chief Executive Officer", "salary": Decimal("1000000.00"),
       "bonus": Decimal(0), "stock_award": Decimal("2000000.00"), "option_award": Decimal(0),
       "incentive_plan_compensation": None, "all_other_compensation": Decimal("100.00"), "total": Decimal("3000100.00"),
       "filing_date": dt.date(2026, 1, 8), "acceptance_time": dt.datetime(2026, 1, 8, 16, 31, 36),  # noqa: DTZ001
       "filing_url": "https://example.com/def14a", "as_of": dt.date(2026, 11, 25)}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        return [dict(ROW)]

    monkeypatch.setattr(usa_executive_compensation, "_read", read)
    return reads


def test_all_years(db):
    got = asyncio.run(usa_executive_compensation.usa_executive_compensation("ZZTA"))
    assert [r.model_dump() for r in got] == [ROW]
    assert db == [(usa_executive_compensation._TICKER_SQL, "ZZTA")]


def test_one_year_and_the_ticker_key(db):
    asyncio.run(usa_executive_compensation.usa_executive_compensation(" zz.b ", 2024))
    assert db == [(usa_executive_compensation._YEAR_SQL, "ZZ-B", 2024)]


@pytest.mark.parametrize("ticker", ["", "  ", None, 5])
def test_blank_ticker_raises_with_no_read(db, ticker):
    with pytest.raises(ValueError, match=r"^give a ticker"):
        asyncio.run(usa_executive_compensation.usa_executive_compensation(ticker))
    assert db == []


def pay(name, filed=8, total=100, **more):
    """A made-up row: filed is the day in January 2026 of its filing."""
    return ROW | {"name_and_position": name, "filing_date": dt.date(2026, 1, filed), "total": Decimal(total),
                  "acceptance_time": dt.datetime(2026, 1, filed, 16, 0)} | more  # noqa: DTZ001


def served(monkeypatch, *rows):
    async def read(sql, *args):
        return [dict(r) for r in rows]

    monkeypatch.setattr(usa_executive_compensation, "_read", read)
    got = asyncio.run(usa_executive_compensation.usa_executive_compensation("ZZTA"))
    return [(r.name_and_position, r.total) for r in got]


def test_a_person_and_year_comes_from_the_newest_filing(monkeypatch):
    rows = [pay("Ann B. Doe Chief Financial Officer", 5, 100), pay("Ann B. Doe President", 9, 120),
            pay("Carl Roe General Counsel", 5, 80), pay("Ann B. Doe Treasurer", 5, 90, year=2024)]
    # Carl Roe is only in the older filing, and another year is another row: both stay.
    assert served(monkeypatch, *rows) == [("Ann B. Doe President", 120), ("Carl Roe General Counsel", 80),
                                          ("Ann B. Doe Treasurer", 90)]


def test_acceptance_time_decides_between_two_filings_of_one_day(monkeypatch):
    early, late = (dt.datetime(2026, 1, 8, h) for h in (9, 17))  # noqa: DTZ001
    rows = [pay("Ann Doe CEO", total=2, acceptance_time=late), pay("Ann Doe Chair", total=1, acceptance_time=early)]
    assert served(monkeypatch, *rows) == [("Ann Doe CEO", 2)]


def test_a_filing_with_no_date_is_the_oldest(monkeypatch):
    old = pay("Ann Doe CEO", total=1) | {"filing_date": None, "acceptance_time": None}
    assert served(monkeypatch, old, pay("Ann Doe Chair", total=2)) == [("Ann Doe Chair", 2)]
    assert served(monkeypatch, old) == [("Ann Doe CEO", 1)]
    # The filing date comes before the acceptance time: a newer filing with no acceptance time is still the newest.
    new = pay("Ann Doe Treasurer", 9, 3) | {"acceptance_time": None}
    assert served(monkeypatch, new, pay("Ann Doe Chair", 8, 2)) == [("Ann Doe Treasurer", 3)]


def test_equal_amounts_in_one_filing_give_one_row_and_different_amounts_stay(monkeypatch):
    assert served(monkeypatch, pay("Ann Doe CEO"), pay("Ann Doe Former CEO")) == [("Ann Doe CEO", 100)]
    assert len(served(monkeypatch, pay("Ann Doe CEO"), pay("Ann Doe Former CEO", bonus=Decimal(7)))) == 2
    assert len(served(monkeypatch, pay("Ann Doe CEO"), pay("Ann Doe Former CEO", total=101))) == 2


@pytest.mark.parametrize(("one", "two"), [
    ("Ann B. Doe, Chief Executive Officer", "Ann B. Doe President and CEO"),
    ("Ann Doe CEO", "Ann B. Doe Former CEO"),  # a missing middle name
    ("Ann B. Doe CEO", "Ann Beth Doe — President"),  # its first letter
    ("Mr. Carl Roe Chair", "CARL ROE, Treasurer"),
    ("Dr. Ann Doe, Ph.D., Chief Medical Officer", "Ann Doe President"),
    ("Carl Roe, Jr., Director", "Carl Roe Jr. Senior Vice President"),
    ("Carl Roe III Chair", "Carl Roe, III (retired)"),
    ("Ann O’Doe CEO", "Ann O'Doe Chair"),
    ("Zoë Müroe CEO", "Zoe Muroe Chair"),
    ("Ann (Annie) B. Doe CEO", 'Ann B. "Annie" Doe Chair'),
    ("Ann B. (Annie) Doe CEO", "Ann B. Doe Chair"),
    ("Ann Doe-Roe CEO", "Ann Doe Roe Chair"),
    ("T.J. Doe CEO", "T. J. Doe Chair"),
    ("Ann van Doe Head of Sales", "Ann van Doe- Treasurer"),
    ("Ann Partner CEO", "Ann Partner Chair"),  # a last name that is also a word of a position
    ("Ann Doe (CEO)", "Ann Doe Sr. Vice President"),
    ("Ann Doe, Esq. President", "Ann Doe Chair"),  # a degree is no first name
    ("Carl Roe Jr., Esq. President", "Carl Roe Jr. Chair"),
    ("Ann Doe, Current President", "Ann Doe Chair"),  # and this word is none
    ("Ann Doe, Previous President", "Ann Doe Chair"),
    ("Ann Doe, Prior President", "Ann Doe Chair"),
    ("Ann Doe, Head", "Ann Doe Chair"),
    ("Ann Doe, Pharm. D.", "Ann Doe Chair"),
    ("Ann Doe, Advisor to the CEO", "Ann Doe Chair"),  # no position directly after the word
    ("Ann Doe, CBE Chair", "Ann Doe President"),  # an honor has more than one capital letter
    ("Ann Doe President, Technology", "Ann Doe Chair"),  # the comma is after the position
    ("Carl Roe Sr. Director", "Carl Roe Chair"),  # Sr. is "Senior" here
    ("Doe, Ann", "DOE ANN"),  # no clear name, but the same letters
    ("Ann Doe Technolo gy Lead", "Ann Doe Technology Lead"),  # as above: a space in a word
])
def test_same_person(monkeypatch, one, two):
    assert served(monkeypatch, pay(one, 5), pay(two, 9)) == [(two, 100)]
    assert served(monkeypatch, pay(two, 9), pay(one, 5)) == [(two, 100)]


@pytest.mark.parametrize(("one", "two"), [
    ("Ann Doe CEO", "Beth Doe CFO"),
    ("Ann Doe CEO", "Ann Roe CFO"),
    ("Ann B. Doe CEO", "Ann C. Doe CFO"),
    ("Ann Beth Doe CEO", "Ann Carla Doe CFO"),
    ("Ann Beth Doe CEO", "Ann Bella Doe CFO"),
    ("Ann B; Doe CEO", "Ann B; Roe CFO"),  # no last name before the end of the name
    ("Carl Roe Jr. CEO", "Carl Roe Sr., Chair"),
    ("Carl Roe II CEO", "Carl Roe III CFO"),
    ("Carl Roe Jr. CEO", "Carl Roe Chair"),  # not clear: father and son
    ("C. Roe CEO", "Carl Roe CEO"),  # not clear: a first letter
    ("C. Doug Roe CEO", "Doug Roe Chair"),
    ("Bill Roe CEO", "William Roe Chair"),
    ("Roe, CEO", "Roe, Chair"),  # no first name
    ("Doe, Ann B. CEO", "Doe, Beth CFO"),
    ("Executive Vice President, Sales", "Executive Vice President, Research"),  # no name, only a position
    ("Chief People Officer Sales", "Chief People Officer Research"),
    ("Retired Ann Doe Chair", "Retired Ann Doe CEO"),  # not clear: a position is before the name
    ("Van Der Doe, Ann", "Van Der Doe, Beth"),  # the last name comes first
    ("Doe-Roe, Ann", "Doe-Roe, Beth"),
    ("Van Der Doe, Ann B. President", "Van Der Doe, Beth C. CFO"),
    ("Ann Beth Carla Roe CEO", "Ann Carla Beth Roe Chair"),  # another order of the middle names
    ("Carl Roe Sr. Chairman", "Carl Roe President"),  # not clear: father and son
    ("Carl Roe Sr. Retired Chairman", "Carl Roe President"),
    ("Ann One Two Three Four Doe CEO", "Ann One Two Three Four Doe Chair"),  # too many words for a name
])
def test_two_persons_or_not_clear_keeps_both(monkeypatch, one, two):
    assert len(served(monkeypatch, pay(one, 5), pay(two, 9))) == 2


@pytest.mark.parametrize(("one", "two"), [
    ("Sr. Vice President, Sales", "Sr. Vice President, Research"),
    ("Van Doe, Al", "Van Doe, Ed"),
    ("VAN DOE, ANN", "VAN DOE, BETH"),
    ("Carl Roe Sr. Chief Executive Officer", "Carl Roe President"),
])
def test_the_known_limit_two_persons_that_look_like_one(monkeypatch, one, two):
    # The module text names these cases. When a better rule keeps both rows, change this test and the text.
    assert served(monkeypatch, pay(one, 5), pay(two, 9)) == [(two, 100)]


def test_a_name_that_fits_two_persons_stays(monkeypatch):
    rows = [pay("Carl A. Roe CEO", 9), pay("Carl Roe Director", 5), pay("Carl B. Roe CFO", 9),
            pay("Carl B. Roe Chair", 5)]
    assert [n for n, _ in served(monkeypatch, *rows)] == ["Carl A. Roe CEO", "Carl Roe Director", "Carl B. Roe CFO"]


def test_sql_leads_with_the_ticker_and_selects_each_field_of_the_row():
    assert usa_executive_compensation._TICKER_SQL.endswith(
        "  FROM reference.executive_compensation\n WHERE ticker = $1\n ORDER BY year DESC, name_and_position\n")
    assert usa_executive_compensation._YEAR_SQL.endswith(
        "  FROM reference.executive_compensation\n WHERE ticker = $1 AND year = $2\n ORDER BY name_and_position\n")
    fields = list(usa_executive_compensation.ExecutiveCompensation.model_fields)
    assert selected(usa_executive_compensation._TICKER_SQL) == selected(usa_executive_compensation._YEAR_SQL) == fields
    assert "ingested_at::date AS as_of" in usa_executive_compensation._TICKER_SQL


def test_synthetic_mode_serves_made_up_rows_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(usa_executive_compensation, "_read", usa_executive_compensation._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks"))
    synthetic = importlib.import_module("_synthetic_usa_executive_compensation")  # the notebook folder is not a package

    synthetic.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(usa_executive_compensation.usa_executive_compensation("aapl", 2025))
    assert len(got) == 3 and {r.year for r in got} == {2025}  # 1 row for each executive and year
    stored = asyncio.run(usa_executive_compensation._read(usa_executive_compensation._YEAR_SQL, "AAPL", 2024))
    year = asyncio.run(usa_executive_compensation.usa_executive_compensation("AAPL", 2024))
    assert (len(stored), len(year)) == (4, 3)  # the made-up older filing
    assert [n for r in year if (n := r.name_and_position).startswith("C.")] == ["C. Person Former General Counsel"]
    assert [r.year for r in asyncio.run(usa_executive_compensation.usa_executive_compensation("AAPL"))][:1] == [2025]
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
