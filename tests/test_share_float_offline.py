"""share_float(): the ticker key, the date range and its defaults, the unknown ticker, the empty range and the SQL that
it sends, with the database faked. The rows are made up: FMP data is not published."""
import asyncio
import datetime as dt
import warnings
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, share_float, sync, usa_industry

D = dt.date
ROWS = [{"ticker": "ZZ-B", "date": D(2026, 12, d), "free_float_pct": Decimal("85.5"), "float_shares": Decimal(1000),
         "outstanding_shares": Decimal(1200)} for d in (4, 11, 18)]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if sql == share_float._COMPANY_SQL:
            return []
        assert sql == share_float._FLOAT_SQL
        return [dict(r) for r in ROWS if r["ticker"] in args[0]]

    monkeypatch.setattr(share_float, "_read", read)
    monkeypatch.setattr(share_float, "today_et", lambda: D(2026, 12, 19))
    return reads


def test_range(db):
    want = [r | {"value_date": r["date"]} for r in ROWS]
    got = asyncio.run(share_float.share_float("ZZ-B", D(2026, 12, 5), D(2026, 12, 18)))
    assert [r.model_dump() for r in got] == want[1:]
    assert db == [(share_float._COMPANY_SQL, "ZZ-B"), (share_float._FLOAT_SQL, ["ZZ-B"])]
    got = asyncio.run(share_float.share_float("ZZ-B", D(2026, 12, 4), D(2026, 12, 17)))
    assert [r.model_dump() for r in got] == want[:2]


def test_defaults_are_the_first_row_and_today_et(db, monkeypatch):
    monkeypatch.setitem(ROWS[0], "date", D(1999, 4, 20))
    assert len(asyncio.run(share_float.share_float(" zz.b "))) == 3
    monkeypatch.setattr(share_float, "today_et", lambda: D(2026, 12, 17))
    assert [r.date.day for r in asyncio.run(share_float.share_float("ZZ-B"))] == [23, 11]
    assert {sql: args for sql, *args in db} == {share_float._COMPANY_SQL: ["ZZ-B"], share_float._FLOAT_SQL: [["ZZ-B"]]}


def test_empty_range_of_a_known_ticker_is_an_empty_list(db):
    assert asyncio.run(share_float.share_float("ZZ-B", D(2027, 1, 1), D(2027, 2, 1))) == []


def test_unknown_ticker_raises(db):
    with pytest.raises(ValueError, match=r"^'nope' is not a ticker of reference.share_float$"):
        asyncio.run(share_float.share_float("nope"))
    assert [sql for sql, *_ in db] == [share_float._COMPANY_SQL, share_float._FLOAT_SQL]


@pytest.mark.parametrize("ticker", ["", "  ", None, 5])
def test_blank_ticker_raises_with_no_read(db, ticker):
    with pytest.raises(ValueError, match=r"is not a ticker of reference.share_float$"):
        asyncio.run(share_float.share_float(ticker))
    assert db == []


def test_start_after_end_raises(db):
    with pytest.raises(ValueError, match="^start must be on or before end$"):
        asyncio.run(share_float.share_float("ZZ-B", D(2026, 12, 2), D(2026, 12, 1)))
    with pytest.raises(ValueError, match="^start must be on or before end$"):  # the default end is today
        asyncio.run(share_float.share_float("ZZ-B", D(2026, 12, 20)))
    assert db == []


def company(monkeypatch, totals, days=(4, 11), shares: Decimal | None = Decimal(1000), own=None):
    """The tickers of one made-up company, all with the same float, one row for each day of December 2026."""
    rows = [{"ticker": t, "date": D(2026, 12, d), "free_float_pct": Decimal(5), "float_shares": shares,
             "outstanding_shares": Decimal(n)} for d in days for t, n in totals.items()]
    rows = [r | {"outstanding_shares": own[r["ticker"]]} if own and r["ticker"] in own else r for r in rows]

    async def read(sql, *args):
        if sql == share_float._COMPANY_SQL:
            return [{"ticker": t} for t in totals if t != args[0]]
        assert sql == share_float._FLOAT_SQL
        return [dict(r) for r in rows if r["ticker"] in args[0]]

    monkeypatch.setattr(share_float, "_read", read)


def floats(ticker, *days):
    """True for each row of the ticker that has a float. days: start and end, or nothing for all the rows."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # test_one_warning_names_the_ticker_and_the_dates reads the warning
        got = asyncio.run(share_float.share_float(ticker, *days))
    assert {r.ticker for r in got} == {ticker} and all(r.outstanding_shares for r in got)
    assert all((r.free_float_pct is None) == (r.float_shares is None) for r in got)
    return [r.float_shares is not None for r in got]


@pytest.mark.parametrize(("totals", "keeps"), [
    ({"ZZ-A": 1100, "ZZ-B": 90000}, {"ZZ-A"}),  # the float of A is on B
    ({"ZZ-A": 300, "ZZ-B": 1100}, {"ZZ-B"}),  # the larger total can be the right one
    ({"ZZ-A": 1100, "ZZ-B": 3000, "ZZ-C": 9000, "ZZ-D": 40000}, {"ZZ-A"}),
    ({"ZZ-A": 1100, "ZZ-B": 2200}, {"ZZ-A", "ZZ-B"}),  # exactly 2 times apart is not more than 2 times
    ({"ZZ-A": 1100, "ZZ-B": 2201}, {"ZZ-A"}),
    ({"ZZ-B": 90000}, {"ZZ-B"}),  # one ticker alone
])
def test_a_copied_float_is_none_in_all_tickers_but_the_closest(monkeypatch, totals, keeps):
    company(monkeypatch, totals)
    assert {t for t in totals if floats(t) == [True, True]} == keeps
    assert all(floats(t) == [False, False] for t in totals.keys() - keeps)


def test_one_warning_names_the_ticker_and_the_dates(monkeypatch):
    company(monkeypatch, {"ZZ-A": 1100, "ZZ-B": 90000}, days=(4, 11, 18))
    with pytest.warns(UserWarning) as caught:
        asyncio.run(share_float.share_float("zz.b"))
    assert [str(w.message) for w in caught] == [
        "ZZ-B: no float in 3 weeks from 2026-12-04 to 2026-12-18: FMP gave the float of another ticker of the company"]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        asyncio.run(share_float.share_float("ZZ-A"))


@pytest.mark.parametrize("total", [None, Decimal(0)])
def test_a_ticker_with_no_total_keeps_its_float(monkeypatch, total):
    company(monkeypatch, {"ZZ-A": 1100, "ZZ-B": 90000}, own={"ZZ-B": total})
    got = asyncio.run(share_float.share_float("ZZ-B"))
    assert [(r.float_shares, r.outstanding_shares) for r in got] == [(Decimal(1000), total)] * 2


def test_the_range_does_not_change_the_rule(monkeypatch):
    company(monkeypatch, {"ZZ-A": 1100, "ZZ-B": 90000}, days=(4, 11, 18))
    assert [floats("ZZ-B", D(2026, 12, d), D(2026, 12, d)) for d in (4, 11, 18)] == [[False]] * 3


def row(day, shares, pct, total=90000, ticker="ZZ-B"):
    """day: of December 2026 (4, 11, 18 and 25 are Fridays), or a date."""
    return {"ticker": ticker, "date": D(2026, 12, day) if isinstance(day, int) else day, "free_float_pct": pct and Decimal(pct),
            "float_shares": shares and Decimal(shares), "outstanding_shares": total and Decimal(total)}


def stored(monkeypatch, *rows):
    """These rows of ZZ-B, and ZZ-A with a right float of 1,000 of 1,100 shares: 1,000 in ZZ-B is a copy."""
    async def read(sql, *_):
        if sql == share_float._COMPANY_SQL:
            return [{"ticker": "ZZ-A"}]
        return sorted([dict(r) for r in rows] + [row(30, 1000, 91, 1100, "ZZ-A")], key=lambda r: r["date"])

    monkeypatch.setattr(share_float, "_read", read)


def read_b(*days):
    """The (day, float, percent, total) of each row of ZZ-B, and the warnings."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        got = asyncio.run(share_float.share_float("ZZ-B", *days))
    return ([(r.date.day, r.float_shares, r.free_float_pct, r.outstanding_shares) for r in got],
            [str(w.message) for w in caught])


NOV_20, NOV_27 = D(2026, 11, 20), D(2026, 11, 27)
LAST_GOOD = "ZZ-B: FMP gave the float of another ticker of the company. The last good float is used: "
NO_FLOAT = "ZZ-B: no float in {}: FMP gave the float of another ticker of the company"


def test_a_copy_gets_the_newest_earlier_good_float_and_keeps_its_own_total(monkeypatch):
    stored(monkeypatch, row(NOV_27, 70000, 77), row(4, 80000, 88), row(11, 1000, 1), row(18, 1000, 1, 91000), row(25, 60000, 66))
    want = [(27, 70000, 77, 90000), (4, 80000, 88, 90000), (11, 80000, 88, 90000), (18, 80000, 88, 91000), (25, 60000, 66, 90000)]
    assert read_b() == (want, [LAST_GOOD + "the value of 2026-12-04 for 2026-12-11, 2026-12-18"])
    # The good row can be before start, and the end changes nothing.
    assert read_b(D(2026, 12, 18), D(2026, 12, 18)) == ([want[3]], [LAST_GOOD + "the value of 2026-12-04 for 2026-12-18"])
    assert read_b(D(2026, 12, 4), D(2026, 12, 4)) == ([want[1]], [])


@pytest.mark.parametrize("bad", [
    row(4, 0, 88), row(4, None, 88), row(4, 80000, None), row(4, 80000, 0),
    row(4, 1000, 83, 1200),  # the float and almost the total of ZZ-A: the rule keeps it, but it is not a good value
    row(4, 1000, 1),  # a copy
    row(4, 80000, 88, 180001), row(4, 80000, 88, 44999),  # another number of shares: before a split
    row(4, 80000, 88, 0), row(4, 80000, 88, None),
])
def test_a_row_with_no_good_float_is_not_used(monkeypatch, bad):
    stored(monkeypatch, row(1, 70000, 77), bad, row(11, 1000, 1))
    assert read_b()[0][-1] == (11, 70000, 77, 90000)


@pytest.mark.parametrize("total", [180000, 45000])
def test_a_total_exactly_2_times_apart_is_near_enough(monkeypatch, total):
    stored(monkeypatch, row(1, 70000, 77), row(4, 80000, 88, total), row(11, 1000, 1))
    assert read_b()[0][-1] == (11, 80000, 88, 90000)


def test_with_no_earlier_good_float_the_cells_stay_empty_and_a_later_one_is_not_used(monkeypatch):
    stored(monkeypatch, row(NOV_20, 1000, 1), row(NOV_27, 1000, 1), row(4, 70000, 77), row(11, 1000, 1), row(18, 60000, 66),
           row(25, 1000, 1))
    rows, texts = read_b()
    assert [r[1] for r in rows] == [None, None, 70000, 70000, 60000, 60000]
    assert [r[2] for r in rows] == [None, None, 77, 77, 66, 66]
    assert texts == [LAST_GOOD + "the value of 2026-12-04 for 2026-12-11; the value of 2026-12-18 for 2026-12-25",
                     NO_FLOAT.format("2 weeks from 2026-11-20 to 2026-11-27")]


@pytest.mark.parametrize("first", [70000, 1000])  # a last good float, and none
def test_the_warning_comes_on_each_call_also_through_sync(monkeypatch, first):
    stored(monkeypatch, row(1, first, 77), row(11, 1000, 1))
    with warnings.catch_warnings(record=True) as caught:
        warnings.resetwarnings()  # the filters of plain Python: the same text one time for each line
        for _ in range(3):
            sync._sync(share_float.share_float)("ZZ-B")
    assert len(caught) == 3
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # the filters of the user still apply
        with pytest.raises(UserWarning):
            sync._sync(share_float.share_float)("ZZ-B")


def test_each_warning_names_the_line_of_the_caller(monkeypatch):
    # No last good float, then one, then a week with no value.
    stored(monkeypatch, row(NOV_27, 1000, 1), row(4, 70000, 77), row(11, 1000, 1), row(25, 60000, 66))

    async def caller():
        return await share_float.share_float("ZZ-B")

    with pytest.warns(UserWarning) as caught:
        asyncio.run(caller())
    here = (__file__, caller.__code__.co_firstlineno + 1)
    assert [(w.filename, w.lineno) for w in caught] == [here, here, here]


# ---- the weeks
LAST_VALUE = "ZZ-B: no stored value in {}. The last value is used: "


def weeks(*days):
    """The (date, value_date, float) of each row of ZZ-B, and the warnings."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        got = asyncio.run(share_float.share_float("ZZ-B", *days))
    return [(r.date, r.value_date, r.float_shares) for r in got], [str(w.message) for w in caught]


@pytest.mark.parametrize("day", range(14, 21))  # Monday to Sunday
def test_a_value_goes_to_the_friday_of_its_week(monkeypatch, day):
    stored(monkeypatch, row(day, 70000, 77))
    friday = D(2026, 12, 18)
    assert weeks() == weeks(friday, friday) == ([(friday, D(2026, 12, day), 70000)], [])
    # start and end select on the Friday, not on the date of FMP.
    assert weeks(D(2026, 12, 19)) == weeks(None, D(2026, 12, 17)) == ([], [])


def test_a_friday_with_a_closed_market_is_the_date_too(monkeypatch):
    stored(monkeypatch, row(26, 70000, 77))
    assert weeks()[0] == [(D(2026, 12, 25), D(2026, 12, 26), 70000)]


def test_the_newest_value_of_a_week_counts(monkeypatch):
    stored(monkeypatch, row(14, 50000, 55), row(16, 60000, 66), row(20, 70000, 77), row(21, 80000, 88))
    assert weeks() == ([(D(2026, 12, 18), D(2026, 12, 20), 70000), (D(2026, 12, 25), D(2026, 12, 21), 80000)], [])


def test_the_rule_for_a_copy_comes_before_the_weeks(monkeypatch):
    # The good value of Wednesday is the last good one for the copy of Saturday.
    stored(monkeypatch, row(4, 60000, 66), row(9, 70000, 77), row(12, 1000, 1))
    friday = D(2026, 12, 11)
    assert weeks(friday) == ([(friday, D(2026, 12, 12), 70000)], [LAST_GOOD + "the value of 2026-12-09 for 2026-12-11"])
    # A copy does not count when a newer value of the week is good.
    stored(monkeypatch, row(4, 60000, 66), row(9, 1000, 1), row(12, 70000, 77))
    assert weeks(friday) == ([(friday, D(2026, 12, 12), 70000)], [])


@pytest.mark.parametrize(("today", "there"), [(D(2026, 12, 14), False), (D(2026, 12, 17), False), (D(2026, 12, 18), True)])
def test_a_week_has_no_row_before_its_friday(monkeypatch, today, there):
    stored(monkeypatch, row(11, 60000, 66), row(14, 70000, 77))
    monkeypatch.setattr(share_float, "today_et", lambda: today)
    for end in (None, D(2027, 1, 31)):
        assert [day for day, *_ in weeks(None, end)[0]] == [D(2026, 12, 11), D(2026, 12, 18)][:1 + there]


def test_a_week_with_no_value_gets_the_last_value_and_a_warning(monkeypatch):
    stored(monkeypatch, row(D(2026, 11, 21), 50000, 55), row(D(2026, 11, 24), 60000, 66), row(19, 70000, 77))
    fridays = [D(2026, 11, 20), NOV_27, D(2026, 12, 4), D(2026, 12, 11), D(2026, 12, 18)]
    tuesday = D(2026, 11, 24)
    want = [(fridays[0], D(2026, 11, 21), 50000), *((day, tuesday, 60000) for day in fridays[1:4]), (fridays[4], D(2026, 12, 19), 70000)]
    text = LAST_VALUE + "the value of 2026-11-24 for "
    assert weeks() == (want, [text.format("2 weeks") + "2026-12-04, 2026-12-11"])
    # The value can be before start, and the next one after end.
    assert weeks(fridays[3], fridays[3]) == ([want[3]], [text.format("1 week") + "2026-12-11"])
    assert weeks(fridays[0], fridays[1]) == (want[:2], [])
    # No week after the last value.
    assert weeks(D(2026, 12, 19)) == ([], [])


@pytest.mark.parametrize(("hole", "filled"), [(26, 26), (27, 0)])
def test_a_long_hole_is_not_filled(monkeypatch, hole, filled):
    stored(monkeypatch, row(D(2026, 12, 18) - dt.timedelta(7 * (hole + 1)), 60000, 66), row(18, 70000, 77))
    rows, texts = weeks()
    assert len(rows) == 2 + filled and len(texts) == (filled > 0)


def test_a_week_with_no_value_after_a_copy_has_the_last_good_float_and_both_warnings(monkeypatch):
    stored(monkeypatch, row(NOV_27, 70000, 77), row(4, 1000, 1, 91000), row(18, 60000, 66))
    rows, texts = read_b()
    assert rows[1:3] == [(4, 70000, 77, 91000), (11, 70000, 77, 91000)]
    assert texts == [LAST_VALUE.format("1 week") + "the value of 2026-12-04 for 2026-12-11",
                     LAST_GOOD + "the value of 2026-11-27 for 2026-12-04, 2026-12-11"]
    stored(monkeypatch, row(4, 1000, 1), row(18, 60000, 66))
    assert read_b()[1][1] == NO_FLOAT.format("2 weeks from 2026-12-04 to 2026-12-11")


def one_ticker_and(monkeypatch, *changes):
    """ZZ-B with a float of 1,000 of 90,000 shares on December 4 and 11, and one row of ZZ-A for each change."""
    company(monkeypatch, {"ZZ-B": 90000})
    alone = share_float._read
    row = {"ticker": "ZZ-A", "date": D(2026, 12, 4), "free_float_pct": Decimal(90), "float_shares": Decimal(1000),
           "outstanding_shares": Decimal(1100)}

    async def read(sql, *args):
        if sql == share_float._COMPANY_SQL:
            return [{"ticker": "ZZ-A"}]
        return sorted([*(row | c for c in changes), *await alone(sql, *args)], key=lambda r: r["date"])

    monkeypatch.setattr(share_float, "_read", read)


@pytest.mark.parametrize("change", [{"float_shares": Decimal(999)}, {"outstanding_shares": None},
                                    {"outstanding_shares": Decimal(0)}])
def test_another_float_or_no_total_is_not_a_copy(monkeypatch, change):
    one_ticker_and(monkeypatch, change)
    rows, texts = read_b()
    assert [r[1] for r in rows] == [1000, 1000] and not texts


@pytest.mark.parametrize("day", [D(2020, 1, 3), D(2026, 12, 5), D(2027, 6, 4)])
def test_the_other_ticker_can_have_the_float_on_any_date(monkeypatch, day):
    one_ticker_and(monkeypatch, {"date": day})
    assert floats("ZZ-B") == [False, False]
    assert floats("ZZ-B", D(2026, 12, 11), D(2026, 12, 11)) == [False]


def test_an_older_total_of_the_ticker_itself_is_not_another_ticker(monkeypatch):
    one_ticker_and(monkeypatch, {"ticker": "ZZ-B", "date": D(2026, 12, 3)})  # the same float of 1,100 shares
    assert floats("ZZ-B") == [True, True]


def test_a_ticker_with_no_row_raises_also_when_the_company_has_rows(monkeypatch):
    company(monkeypatch, {"ZZ-A": 1100})
    with pytest.raises(ValueError, match="^'ZZ-B' is not a ticker of reference.share_float$"):
        asyncio.run(share_float.share_float("ZZ-B"))


def test_the_total_of_the_nearest_date_decides(monkeypatch):
    # 50,000 shares are not more than 2 times apart from 90,000, 1,100 shares are.
    near, far = {"outstanding_shares": Decimal(50000)}, {"outstanding_shares": Decimal(1100)}
    one_ticker_and(monkeypatch, near | {"date": D(2026, 12, 3)}, far | {"date": D(2026, 12, 12)})
    assert floats("ZZ-B") == [True, False]
    # December 11 is 2 days from both rows: the older one decides.
    one_ticker_and(monkeypatch, near | {"date": D(2026, 12, 9)}, far | {"date": D(2026, 12, 13)})
    assert floats("ZZ-B") == [True, True]
    # A nearer row with no total does not count.
    one_ticker_and(monkeypatch, {"outstanding_shares": None}, far | {"date": D(2026, 12, 13)})
    assert floats("ZZ-B") == [False, False]


@pytest.mark.parametrize("shares", [None, Decimal(0)])
def test_no_float_is_not_a_copy(monkeypatch, shares):
    company(monkeypatch, {"ZZ-A": 1100, "ZZ-B": 90000}, shares=shares)
    got = asyncio.run(share_float.share_float("ZZ-B"))
    assert [(r.float_shares, r.free_float_pct) for r in got] == [(shares, Decimal(5))] * 2


def test_company_sql_takes_active_tickers_of_the_same_cik_and_no_etf():
    assert " ".join(share_float._COMPANY_SQL.split()) == (
        "SELECT p.ticker FROM reference.company_profiles p JOIN reference.tickers t ON t.ticker = p.ticker"
        " WHERE p.cik = (SELECT cik FROM reference.company_profiles WHERE ticker = $1) AND p.cik <> ''"
        " AND p.ticker <> $1 AND t.is_active AND p.is_etf IS NOT TRUE")


def test_sql_reads_the_index_and_selects_each_field_of_the_row():
    select, rest = share_float._FLOAT_SQL.split("  FROM ")
    assert rest == "reference.share_float\n WHERE symbol = ANY($1)\n ORDER BY date\n"
    assert select == "\nSELECT symbol AS ticker, date, free_float_pct, float_shares, outstanding_shares\n"
    assert list(share_float.ShareFloat.model_fields) == ["ticker", "date", "value_date", "free_float_pct",
                                                         "float_shares", "outstanding_shares"]


def test_synthetic_mode_serves_made_up_rows_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(share_float, "_read", share_float._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks"))
    import _synthetic_share_float  # pyright: ignore[reportMissingImports] - on sys.path only at run time

    _synthetic_share_float.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(share_float.share_float("aapl", D(2026, 7, 1), D(2026, 7, 31)))
    assert got and all(r.ticker == "AAPL" and D(2026, 7, 1) <= r.date <= D(2026, 7, 31) for r in got)
    assert [r.date for r in got] == sorted(r.date for r in got)
    with pytest.warns(UserWarning, match="the value of 2026-10-10 for 2026-10-16, 2026-10-23$"):  # the made-up copy
        got = asyncio.run(share_float.share_float("GOOG", D(2026, 10, 9), D(2026, 10, 23)))
    assert len(got) == 3 and len({(r.float_shares, r.free_float_pct) for r in got}) == 1
    with pytest.warns(UserWarning, match="^GOOGL: no stored value in 1 week. .* for 2026-10-23$"):
        assert len(asyncio.run(share_float.share_float("GOOGL", D(2026, 10, 9), D(2026, 10, 23)))) == 3
    with pytest.warns(UserWarning, match="^MSFT: no stored value in 2 weeks. .* for 2026-09-11, 2026-09-18$"):
        assert len(asyncio.run(share_float.share_float("MSFT", D(2026, 9, 1), D(2026, 9, 30)))) == 4
    with pytest.raises(ValueError, match="is not a ticker"):
        asyncio.run(share_float.share_float("NOT-A-TICKER"))
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
