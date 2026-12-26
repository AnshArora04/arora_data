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
READ = dt.datetime(2026, 12, 1, tzinfo=dt.UTC)  # ingested_at of the made-up read
# A schedule about another issuer, under the same ticker.
OTHER = {**ROW, "cik": "0000000002", "cusip": "000000002", "name_of_reporting_person": "Made-Up Bank"}
CIKS = {"ZZ-B": "0000000001"}  # the read of reference.company_profiles gives no row for a ticker with no CIK


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if sql == bo._CIK_SQL:
            return [{"ticker": args[0], "cik": CIKS[args[0]]}] if args[0] in CIKS else []
        return [{"ingested_at": READ, **ROW}, {"ingested_at": READ, **OTHER}]

    monkeypatch.setattr(bo, "_read", read)
    return reads


def test_all_rows_with_own_only_false(db):
    got = asyncio.run(bo.usa_beneficial_ownership(" zz.b ", dt.date(2026, 1, 1), dt.date(2026, 12, 1), own_only=False))
    assert [r.model_dump() for r in got] == [ROW, OTHER]
    assert db == [(bo._SQL, ["ZZ-B"], dt.date(2026, 1, 1), dt.date(2026, 12, 1))]


def test_the_default_keeps_the_reports_about_the_company_of_the_ticker(db):
    # Operator decision of 2026-12-20: own_only=True, by the CIK in reference.company_profiles.
    got = asyncio.run(bo.usa_beneficial_ownership(" zz.b ", dt.date(2026, 1, 1), dt.date(2026, 12, 1)))
    assert [r.model_dump() for r in got] == [ROW]
    assert db == [(bo._CIK_SQL, "ZZ-B"), (bo._SQL, ["ZZ-B"], dt.date.min, dt.date.max)]  # all the dates, for the warning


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
        return [{"ticker": "ZZ-B", "cik": ROW["cik"]}] if sql == bo._CIK_SQL else [{"ingested_at": READ, **r} for r in rows]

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
                     "the company, or another company. own_only=False for ZZ-B gives them"]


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


def filing(number, path="1", day=NEW, **changes):
    """A made-up row of the filing with this accession number."""
    return {**ROW, "filing_date": day, "url": f"https://example.com/data/{path}/{number:018d}/a.htm", **changes}


BEFORE = READ - dt.timedelta(days=60)
FOLDER = "https://example.com/data/1/"


@pytest.mark.parametrize(("rows", "kept"), [
    # An older read of the same filing, with another amount or another space in the name.
    ([filing(1, ingested_at=BEFORE, amount_beneficially_owned=5), filing(1)], [1]),
    ([filing(1), filing(1, ingested_at=BEFORE, name_of_reporting_person="Made-Up\xa0Advisers")], [0]),
    # The old path has the CIK of the person, the new one that of the company: one accession number, one filing.
    ([filing(1, path="2", ingested_at=BEFORE), filing(1)], [1]),
    # A person that only the older read has is not given.
    ([filing(1), filing(1, ingested_at=BEFORE, name_of_reporting_person="Small Unit")], [0]),
    # Another filing that the newest read does not have stays, also with equal values on the same day.
    ([filing(1, ingested_at=BEFORE), filing(2)], [0, 1]),
    # A number with 2 filing dates: each date is a filing.
    ([filing(1, ingested_at=BEFORE), filing(1, day=OLD)], [0, 1]),
    # A folder can hold reports about 2 companies of one day.
    ([filing(1, url=FOLDER, cik="0000000002", ingested_at=BEFORE), filing(1, url=FOLDER)], [0, 1]),
    # One read, one filing: 2 persons stay, one report under 2 paths is given one time.
    ([filing(1), filing(1, name_of_reporting_person="Second Person")], [0, 1]),
    ([filing(1), filing(1, path="2")], [0]),
    ([filing(1), filing(1, path="2", sole_voting_power=11)], [0, 1]),
    # A folder is not a filing: its row goes only when the same report is there with a number.
    ([filing(1, url=FOLDER, ingested_at=BEFORE), filing(1)], [1]),
    ([filing(1, url=FOLDER, amount_beneficially_owned=5), filing(1)], [0, 1]),
    ([filing(1, url=FOLDER, name_of_reporting_person="Second Person"), filing(1)], [0, 1]),
    ([filing(1, url=FOLDER, cik="0000000002"), filing(1)], [0, 1]),
    ([filing(1, url=FOLDER, day=OLD), filing(1)], [0, 1]),
    ([filing(1, url=FOLDER), filing(1, url=FOLDER, ingested_at=BEFORE, amount_beneficially_owned=5)], [0]),
    ([filing(1, url=None), filing(2)], [1]),
])
def test_each_filing_gives_the_rows_of_its_newest_read_one_time(monkeypatch, rows, kept):
    async def read(sql, *_args):
        return [{"ticker": "ZZ-B", "cik": ROW["cik"]}] if sql == bo._CIK_SQL else [{"ingested_at": READ, **r} for r in rows]

    monkeypatch.setattr(bo, "_read", read)
    want = [bo.BeneficialOwnership(**{k: v for k, v in rows[i].items() if k != "ingested_at"}) for i in kept]
    assert asyncio.run(bo.usa_beneficial_ownership("ZZ-B", own_only=False)) == want
    assert asyncio.run(bo.usa_beneficial_ownership("ZZ-B")) == [r for r in want if r.cik == ROW["cik"]]


def test_each_ticker_of_a_company_gives_the_reports_of_all_its_tickers(monkeypatch):
    asked = []
    stored = [filing(1, symbol="ZZ-A", ingested_at=BEFORE), filing(1, symbol="ZZ-B"),  # one report, moved to ZZ-B
              filing(2, symbol="ZZ-A"), filing(3, symbol="ZZ-A"), filing(3, path="2", symbol="ZZ-B"),
              *({**r, "symbol": "ZZ-A"} for r in reports("0000000002", 5, OLD))]  # an old CIK under ZZ-A only

    async def read(sql, *args):
        asked.append(args)
        if sql == bo._CIK_SQL:
            return [{"ticker": t, "cik": ROW["cik"]} for t in ("ZZ-A", "ZZ-B")]
        return [{"ingested_at": READ, **r} for r in stored if r["symbol"] in args[0]]

    monkeypatch.setattr(bo, "_read", read)
    lists = []
    for ticker in ("ZZ-A", "ZZ-B"):  # both warn: the old rows are under ZZ-A only
        with pytest.warns(UserWarning, match=f"^{ticker}: 5 rows under CIK 0000000002 .* own_only=False for ZZ-A gives them$"):
            lists.append(asyncio.run(bo.usa_beneficial_ownership(ticker)))
    got = lists[1]
    assert lists[0] == got
    assert [(r.symbol, r.url) for r in got] == [(stored[i]["symbol"], stored[i]["url"]) for i in (1, 2, 3)]
    assert asked[2:] == [("ZZ-B",), (["ZZ-A", "ZZ-B"], dt.date.min, dt.date.max)]
    assert [r.symbol for r in asyncio.run(bo.usa_beneficial_ownership("ZZ-B", own_only=False))] == ["ZZ-B", "ZZ-B"]


def test_a_ticker_whose_old_rows_all_have_a_newer_read_under_the_other_ticker_warns(monkeypatch):
    # The newest read of each filing is under ZZ-A, all under an old CIK: ZZ-B gives an empty list, and says why.
    old = [filing(n, cik="0000000002") for n in (1, 2)]
    stored = [*({**r, "symbol": "ZZ-B", "ingested_at": BEFORE} for r in old), *({**r, "symbol": "ZZ-A"} for r in old)]

    async def read(sql, *args):
        if sql == bo._CIK_SQL:
            return [{"ticker": t, "cik": ROW["cik"]} for t in ("ZZ-A", "ZZ-B")]
        return [{"ingested_at": READ, **r} for r in stored]

    monkeypatch.setattr(bo, "_read", read)
    with pytest.warns(UserWarning, match="^ZZ-B: 2 rows under CIK 0000000002 .* own_only=False for ZZ-A gives them$"):
        assert asyncio.run(bo.usa_beneficial_ownership("ZZ-B")) == []


def test_an_old_cik_of_two_tickers_that_change_on_other_days_warns_for_each_ticker(monkeypatch):
    # ZZ-A has the present CIK before the last report on the old CIK under ZZ-B.
    day = dt.timedelta(days=1)
    stored = [*({**r, "symbol": "ZZ-A"} for r in reports("0000000002", 5, OLD)), {**ROW, "symbol": "ZZ-A", "filing_date": OLD + 9 * day},
              *({**r, "symbol": "ZZ-B"} for r in reports("0000000002", 5, OLD + 20 * day)),
              {**ROW, "symbol": "ZZ-B", "filing_date": OLD + 22 * day}]  # before the end of its old CIK: only ZZ-A shows it

    async def read(sql, *args):
        if sql == bo._CIK_SQL:
            return [{"ticker": t, "cik": ROW["cik"]} for t in ("ZZ-A", "ZZ-B")]
        return [{"ingested_at": READ, **r, "url": f"https://example.com/{n}"} for n, r in enumerate(stored)]

    monkeypatch.setattr(bo, "_read", read)
    for ticker in ("ZZ-A", "ZZ-B"):
        with pytest.warns(UserWarning, match=f"^{ticker}: 10 rows under CIK 0000000002 .* own_only=False for ZZ-A, ZZ-B gives"):
            assert len(asyncio.run(bo.usa_beneficial_ownership(ticker))) == 2


def test_an_old_cik_of_one_ticker_that_ends_after_the_first_own_report_of_the_other_ticker_warns(monkeypatch):
    # ZZ-A has only the present CIK. The old CIK of ZZ-B ends later, by the first own report of ZZ-B.
    day = dt.timedelta(days=1)
    stored = [{**ROW, "symbol": "ZZ-A", "filing_date": OLD}, *({**r, "symbol": "ZZ-B"} for r in reports("0000000002", 5, OLD + day)),
              {**ROW, "symbol": "ZZ-B", "filing_date": OLD + 9 * day}]

    async def read(sql, *args):
        if sql == bo._CIK_SQL:
            return [{"ticker": t, "cik": ROW["cik"]} for t in ("ZZ-A", "ZZ-B")]
        return [{"ingested_at": READ, **r, "url": f"https://example.com/{n}"} for n, r in enumerate(stored)]

    monkeypatch.setattr(bo, "_read", read)
    for ticker in ("ZZ-A", "ZZ-B"):
        with pytest.warns(UserWarning, match=f"^{ticker}: 5 rows under CIK 0000000002 .* own_only=False for ZZ-B gives"):
            assert len(asyncio.run(bo.usa_beneficial_ownership(ticker))) == 2


def test_an_old_cik_under_a_ticker_with_no_own_report_warns(monkeypatch):
    stored = [*({**r, "symbol": "ZZ-A"} for r in reports("0000000002", 5, OLD)), {**ROW, "symbol": "ZZ-B", "filing_date": NEW}]

    async def read(sql, *args):
        if sql == bo._CIK_SQL:
            return [{"ticker": t, "cik": ROW["cik"]} for t in ("ZZ-A", "ZZ-B")]
        return [{"ingested_at": READ, **r, "url": f"https://example.com/{n}"} for n, r in enumerate(stored)]

    monkeypatch.setattr(bo, "_read", read)
    with pytest.warns(UserWarning, match="^ZZ-B: 5 rows under CIK 0000000002 .* own_only=False for ZZ-A gives"):
        assert len(asyncio.run(bo.usa_beneficial_ownership("ZZ-B"))) == 1


def test_an_empty_cik_never_joins_two_companies():
    # In SQL, NULL = NULL is not true: a profile with no CIK gives no row. An empty text is equal to itself.
    assert bo._CIK_SQL.endswith(" WHERE cik = (SELECT cik FROM reference.company_profiles WHERE ticker = $1) AND cik <> ''\n")


def test_defaults_are_all_history_until_today(db, monkeypatch):
    asyncio.run(bo.usa_beneficial_ownership("ZZ-B", own_only=False))
    assert db[-1] == (bo._SQL, ["ZZ-B"], dt.date.min, today_et())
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
    assert rest == ("gov.beneficial_ownership\n WHERE symbol = ANY($1) AND filing_date >= $2 AND filing_date <= $3\n"
                    " ORDER BY filing_date, name_of_reporting_person, cik, transaction_hash\n")
    assert [c.split()[-1] for c in select.removeprefix("\nSELECT ").split(",")] == [
        *bo.BeneficialOwnership.model_fields, "ingested_at"]


def test_synthetic_mode_serves_made_up_reports_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(bo, "_read", bo._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks"))
    import _synthetic_usa_beneficial_ownership as synthetic  # pyright: ignore[reportMissingImports] - on sys.path only at run time

    synthetic.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(bo.usa_beneficial_ownership("aapl", dt.date(2020, 1, 1), dt.date(2025, 12, 31)))
    assert got and {r.symbol for r in got} == {"AAPL"}
    assert all(dt.date(2020, 1, 1) <= r.filing_date <= dt.date(2025, 12, 31) for r in got)
    assert [r.filing_date for r in got] == sorted(r.filing_date for r in got)
    tsla = asyncio.run(bo.usa_beneficial_ownership("TSLA", dt.date(2023, 1, 26), dt.date(2024, 3, 1)))
    assert len({r.name_of_reporting_person for r in tsla if r.amount_beneficially_owned}) == 4  # the one-date example
    jpm = asyncio.run(bo.usa_beneficial_ownership("JPM", own_only=False))
    assert len({r.cik for r in jpm}) > 1  # schedules about other issuers
    assert {r.cik for r in asyncio.run(bo.usa_beneficial_ownership("JPM"))} == {synthetic._CIKS["JPM"]}  # the default
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
