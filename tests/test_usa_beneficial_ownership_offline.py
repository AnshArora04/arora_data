"""usa_beneficial_ownership(): the ticker key, the date range, the SQL that the read sends and the synthetic switch, with the
database faked. The rows are made up: FMP data is not published."""
import asyncio
import datetime as dt
import warnings
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, usa_beneficial_ownership as bo, usa_industry
from arora_data.dates import today_et

ROW = {"symbol": "ZZ-B", "cik": "0000000001", "cusip": "000000001", "filing_date": dt.date(2026, 4, 29),
       "accepted_date": dt.date(2026, 4, 29), "name_of_reporting_person": "Made-Up Advisers", "citizenship": "Delaware",
       "type_of_reporting_person": "IA", "sole_voting_power": 10, "shared_voting_power": 0,
       "sole_dispositive_power": 100, "shared_dispositive_power": 0, "amount_beneficially_owned": 100,
       "percent_of_class": Decimal("7.5"), "url": "https://example.com/13g"}
# A schedule about another issuer, under the same ticker.
OTHER = {**ROW, "cik": "0000000002", "cusip": "000000002", "name_of_reporting_person": "Made-Up Bank"}
CIKS = {"ZZ-B": "0000000001", "NOCIK": None}  # reference.company_profiles: NOCIK has a profile with no CIK


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if sql == bo._CIK_SQL:
            return [{"cik": CIKS[args[0]]}] if args[0] in CIKS else []
        return [dict(ROW), dict(OTHER)]

    monkeypatch.setattr(bo, "_read", read)
    return reads


def test_all_rows_with_own_only_false(db):
    got = asyncio.run(bo.usa_beneficial_ownership(" zz.b ", dt.date(2026, 1, 1), dt.date(2026, 12, 1), own_only=False))
    assert [r.model_dump() for r in got] == [ROW, OTHER]
    assert db == [(bo._SQL, "ZZ-B", dt.date(2026, 1, 1), dt.date(2026, 12, 1))]


def test_the_default_keeps_the_reports_about_the_company_of_the_ticker(db):
    # Operator decision of 2026-12-20: own_only=True, by the CIK in reference.company_profiles.
    got = asyncio.run(bo.usa_beneficial_ownership(" zz.b ", dt.date(2026, 1, 1), dt.date(2026, 12, 1)))
    assert [r.model_dump() for r in got] == [ROW]
    assert db == [(bo._CIK_SQL, "ZZ-B"), (bo._SQL, "ZZ-B", dt.date.min, dt.date.max)]  # all the dates, for the warning


@pytest.mark.parametrize("ticker", ["NOCIK", "ZZZZ"])
def test_a_ticker_with_no_cik_raises_before_the_report_read_unless_own_only_is_false(db, ticker):
    with pytest.raises(ValueError, match=f"^{ticker} has no CIK in reference.company_profiles: give own_only=False"):
        asyncio.run(bo.usa_beneficial_ownership(ticker))
    assert db == [(bo._CIK_SQL, ticker)]
    assert len(asyncio.run(bo.usa_beneficial_ownership(ticker, own_only=False))) == 2


def reports(cik, persons, first, n=None):
    """n rows (default: one for each person) about cik, one each day from first."""
    return [{**ROW, "cik": cik, "name_of_reporting_person": f"Person {i % persons}",
             "filing_date": first + dt.timedelta(days=i)} for i in range(n or persons)]


def own_only(monkeypatch, rows, start=None, end=None):
    """The rows and the warning texts of a default call on made-up stored rows."""
    async def read(sql, *_args):
        return [{"cik": ROW["cik"]}] if sql == bo._CIK_SQL else [dict(r) for r in rows]

    monkeypatch.setattr(bo, "_read", read)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        got = asyncio.run(bo.usa_beneficial_ownership("ZZ-B", start, end))
    return got, [str(w.message) for w in caught]


OLD, NEW = dt.date(2010, 1, 1), dt.date(2015, 1, 1)


def test_all_rows_under_other_ciks_give_an_empty_list_and_one_warning(monkeypatch):
    got, texts = own_only(monkeypatch, reports("0000000002", 1, OLD, n=2))
    assert got == []
    assert texts == ["ZZ-B: 2 rows under CIK 0000000002 (2010-01-01 to 2010-01-02) are not given. It can be an old CIK of "
                     "the company, or another company. own_only=False gives them"]


def test_the_warning_names_the_3_largest_ciks(monkeypatch):
    rows = [r for i in range(2, 7) for r in reports(f"000000000{i}", 1, OLD, n=i)]
    _, texts = own_only(monkeypatch, sorted(rows, key=lambda r: r["filing_date"]))
    assert len(texts) == 1
    assert "20 rows under CIK 0000000006, 0000000005, 0000000004 and 2 more (2010-01-01 to 2010-01-06)" in texts[0]


def test_an_old_cik_with_5_persons_that_ends_by_the_first_own_report_warns(monkeypatch):
    old = reports("0000000002", 5, NEW - dt.timedelta(days=4))  # the last old report is on the day of the first own one
    got, texts = own_only(monkeypatch, old + reports(ROW["cik"], 1, NEW))
    assert [r.cik for r in got] == [ROW["cik"]]
    assert len(texts) == 1 and "5 rows under CIK 0000000002 (2014-12-28 to 2015-01-01)" in texts[0]


@pytest.mark.parametrize("other", [
    reports("0000000002", 4, OLD, n=9),  # too few persons
    reports("0000000002", 5, NEW - dt.timedelta(days=3)),  # it goes on after the first own report
    reports("0000000002", 4, OLD) + [{**ROW, "cik": "0000000002", "name_of_reporting_person": "PERSON 0",
                                      "filing_date": NEW}],  # one person in 2 letter cases
])
def test_another_cik_that_does_not_look_like_an_old_one_gives_no_warning(monkeypatch, other):
    rows = sorted(other + reports(ROW["cik"], 1, NEW), key=lambda r: r["filing_date"])
    got, texts = own_only(monkeypatch, rows)
    assert (len(got), texts) == (1, [])


def test_the_warning_counts_only_the_ciks_that_look_like_an_old_one(monkeypatch):
    rows = (reports("0000000003", 1, OLD - dt.timedelta(days=30), n=9) + reports("0000000002", 5, OLD)
            + reports("0000000003", 1, OLD + dt.timedelta(days=30), n=9) + reports(ROW["cik"], 1, NEW))
    _, texts = own_only(monkeypatch, rows)
    assert len(texts) == 1 and "ZZ-B: 5 rows under CIK 0000000002 (2010-01-01 to 2010-01-05) are" in texts[0]


# An old CIK with 5 persons, then the present one, with 1 later report about another issuer.
CHANGED = reports("0000000002", 5, OLD) + reports(ROW["cik"], 3, NEW) + reports("0000000004", 1, dt.date(2016, 1, 1))


@pytest.mark.parametrize(("start", "end", "own", "text"), [
    (dt.date(2010, 1, 2), dt.date(2010, 1, 3), 0, "2 rows under CIK 0000000002 (2010-01-02 to 2010-01-03)"),
    (dt.date(2010, 1, 5), dt.date(2015, 1, 2), 2, "1 rows under CIK 0000000002 (2010-01-05 to 2010-01-05)"),
    (dt.date(2015, 1, 1), None, 3, None),  # no row of the old CIK is in the range
])
def test_a_short_range_of_a_changed_ticker_warns_about_its_own_rows(monkeypatch, start, end, own, text):
    got, texts = own_only(monkeypatch, CHANGED, start, end)
    assert len(got) == own
    assert len(texts) == (text is not None) and (text is None or text in texts[0])


def test_a_short_range_of_a_clean_ticker_gives_no_warning(monkeypatch):
    # In 2010 alone, all the rows are under another CIK with 5 persons. The full history shows that it is another issuer.
    rows = reports(ROW["cik"], 1, OLD - dt.timedelta(days=400)) + reports("0000000002", 5, OLD) + reports(ROW["cik"], 1, NEW)
    for start, end in ((OLD, dt.date(2010, 12, 31)), (OLD, NEW)):
        got, texts = own_only(monkeypatch, rows, start, end)
        assert ([r.filing_date for r in got], texts) == ([NEW] if end == NEW else [], [])


def test_5_own_reports_on_one_day_give_no_warning(monkeypatch):
    own = [{**r, "filing_date": NEW} for r in reports(ROW["cik"], 5, NEW)]
    got, texts = own_only(monkeypatch, own)
    assert (len(got), texts) == (5, [])


def test_no_stored_row_gives_no_warning(monkeypatch):
    assert own_only(monkeypatch, []) == ([], [])


def test_defaults_are_all_history_until_today(db, monkeypatch):
    asyncio.run(bo.usa_beneficial_ownership("ZZ-B", own_only=False))
    assert db[-1] == (bo._SQL, "ZZ-B", dt.date.min, today_et())
    late = today_et() + dt.timedelta(days=1)
    assert own_only(monkeypatch, [{**ROW, "filing_date": dt.date(1990, 1, 1)}, {**ROW, "filing_date": late}])[0] == [
        bo.BeneficialOwnership(**{**ROW, "filing_date": dt.date(1990, 1, 1)})]


@pytest.mark.parametrize("ticker", ["", "  ", None, 5])
def test_blank_ticker_raises(db, ticker):
    with pytest.raises(ValueError, match=r"is not a ticker$"):
        asyncio.run(bo.usa_beneficial_ownership(ticker))
    assert db == []


def test_start_after_end_raises(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        asyncio.run(bo.usa_beneficial_ownership("AAPL", dt.date(2026, 2, 1), dt.date(2026, 1, 1)))
    assert db == []


def test_sql_reads_the_symbol_index_and_selects_each_field():
    select, rest = bo._SQL.split("  FROM ")
    assert rest == ("gov.beneficial_ownership\n WHERE symbol = $1 AND filing_date >= $2 AND filing_date <= $3\n"
                    " ORDER BY filing_date, name_of_reporting_person, cik, transaction_hash\n")
    assert [c.split()[-1] for c in select.removeprefix("\nSELECT ").split(",")] == list(bo.BeneficialOwnership.model_fields)


def test_synthetic_mode_serves_made_up_reports_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(bo, "_read", bo._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "gov"))
    import _synthetic_usa_beneficial_ownership as synthetic  # pyright: ignore[reportMissingImports] - on sys.path only at run time

    synthetic.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(bo.usa_beneficial_ownership("aapl", dt.date(2020, 1, 1), dt.date(2025, 12, 31)))
    assert got and {r.symbol for r in got} == {"AAPL"}
    assert all(dt.date(2020, 1, 1) <= r.filing_date <= dt.date(2025, 12, 31) for r in got)
    assert [r.filing_date for r in got] == sorted(r.filing_date for r in got)
    jpm = asyncio.run(bo.usa_beneficial_ownership("JPM", own_only=False))
    assert len({r.cik for r in jpm}) > 1  # schedules about other issuers
    assert {r.cik for r in asyncio.run(bo.usa_beneficial_ownership("JPM"))} == {synthetic._CIKS["JPM"]}  # the default
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
