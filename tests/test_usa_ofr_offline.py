"""usa_ofr() and usa_ofr_series(): lookup by id or name, gaps and labels, the ended and stale flags and no rows for an ended or
stale series, with the database faked."""
import asyncio
import warnings
from datetime import timedelta
from datetime import date
from decimal import Decimal

import pytest

from arora_data import _readers, usa_ofr

# These rows are the rows of the OFR-FULL dry run (feature/ofr-full @ 64ea8d6), with the OFR names, units and datasets.
# The latest dates are the prod dates of 2026-12-20: NYPD-PD_RP_ABS_GE30-A ended on 2021-12-29, and NYPD-PD_SB_TOT-A
# has no value on any day.
STFM, FSI = "ofr/short_term_funding", "ofr/financial_stress_index"
TODAY, LATEST = date(2026, 12, 18), date(2026, 12, 16)
NYPD, EMPTY = "NYPD-PD_RP_ABS_GE30-A", "NYPD-PD_SB_TOT-A"


def series(series_id, dataset, name, units, category, first, latest: date | None = LATEST):
    return _readers.IndicatorSeries(series_id=series_id, dataset=dataset, name=name, units=units, frequency="daily",
                                    category=category, first_date=first, latest_date=latest)


STORED = [
    series("OFR_FSI", FSI, "OFR Financial Stress Index", "index", "fsi", date(2000, 1, 3)),
    series("OFR_FSI_EQUITY_VALUATION", FSI, "OFR FSI: equity valuation", "index", "fsi", date(2000, 1, 3)),
    series("REPO-DVP_AR_OO-P", STFM, "DVP Service Average Rate: Overnight/Open (Preliminary)", "percent", "repo",
           date(2018, 5, 8)),
    series(NYPD, STFM, "Primary dealer repo: ABS, 30 days or more", "USD millions", "nypd", date(2015, 1, 7),
           date(2021, 12, 29)),
    series(EMPTY, STFM, "Primary dealer securities borrowed: total", "USD millions", "nypd", None, None),
]
VALUES = {
    NYPD: [(date(2000, 1, 5), "12")],
    "OFR_FSI": [(date(2000, 1, 3), "2.14"), (date(2000, 1, 4), "2.421"), (date(2000, 1, 5), "2.297")],
    "OFR_FSI_EQUITY_VALUATION": [(date(2000, 1, 3), "-0.051"), (date(2000, 1, 4), "0.079"), (date(2000, 1, 5), "0.08")],
    # 2018-05-07 is the first DVP day. It has no value, thus the table has NULL.
    "REPO-DVP_AR_OO-P": [(date(2018, 5, 7), None), (date(2018, 5, 8), "1.69"), (date(2018, 5, 9), "1.70")],
}
D1, D3 = date(2000, 1, 3), date(2000, 1, 5)
R1, R2, R3 = date(2018, 5, 7), date(2018, 5, 8), date(2018, 5, 9)


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def stored(sql):
        reads.append("series")
        assert sql is usa_ofr._SERIES_SQL
        return STORED

    async def read_values(table, key, start, end, dataset=None):
        reads.append((table, key, start, end, dataset))
        return [_readers.Value(date=d, value=None if v is None else Decimal(v), units="Old Units", frequency="daily")
                for d, v in VALUES.get(key, []) if start <= d <= end]

    monkeypatch.setattr(usa_ofr._readers, "_indicator_series", stored)
    monkeypatch.setattr(usa_ofr._readers, "_read_values", read_values)
    monkeypatch.setattr(usa_ofr, "today_et", lambda: TODAY)
    return reads


def run(name, start=D1, end=D3):
    return asyncio.run(usa_ofr.usa_ofr(name, start, end))


def warned(name, start=D1, end=D3):
    """The rows of one call and the text of each warning that it gave."""
    with warnings.catch_warnings(record=True) as caught:
        rows = run(name, start, end)
    return rows, [str(w.message) for w in caught]


def test_by_id_oldest_first_with_name_and_latest_units(db):
    assert [(v.series_id, v.name, v.date, v.value, v.units) for v in run("OFR_FSI")] == [
        ("OFR_FSI", "OFR Financial Stress Index", d, Decimal(x), "index")
        for d, x in [(D1, "2.14"), (date(2000, 1, 4), "2.421"), (D3, "2.297")]]
    assert db == ["series", ("indicators.ofr", "OFR_FSI", D1, D3, FSI)]


def test_an_id_or_name_in_any_case_and_spacing_is_the_same_series_with_nulls_left_out(db):
    rows = run("REPO-DVP_AR_OO-P", R1, R3)
    name = "dvp service average rate:  OVERNIGHT/open (preliminary)"
    assert run(" repo-dvp_ar_oo-p ", R1, R3) == run(name, R1, R3) == rows
    assert [(v.date, v.value) for v in rows] == [(R2, Decimal("1.69")), (R3, Decimal("1.70"))]
    assert db[-1] == ("indicators.ofr", "REPO-DVP_AR_OO-P", R1, R3, STFM)


def test_negative_values_are_kept(db):
    assert [v.value for v in run("ofr fsi: equity valuation")][0] == Decimal("-0.051")


def test_the_range_reaches_the_read_and_end_defaults_to_today_eastern(db, monkeypatch):
    monkeypatch.setattr(usa_ofr, "today_et", lambda: date(2000, 1, 4))
    assert [v.date for v in asyncio.run(usa_ofr.usa_ofr("OFR_FSI", D1))] == [D1, date(2000, 1, 4)]
    assert db[-1] == ("indicators.ofr", "OFR_FSI", D1, date(2000, 1, 4), FSI)


@pytest.mark.parametrize("bad", ["sofr", "", "OFR FSI", "DVP Repo — Avg Rate, Overnight", None, 5])
def test_an_unknown_series_raises_before_any_read(db, bad):
    with pytest.raises(ValueError, match=r"is not a stored OFR series: use an id or name from usa_ofr_series\(\)"):
        run(bad)
    assert db == ["series"]


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        run("OFR_FSI", D3, D1)
    assert db == []


def test_ofr_series_gives_each_series_with_its_ended_and_stale_flags(db):
    listed = asyncio.run(usa_ofr.usa_ofr_series())
    assert [(s.series_id, s.ended, s.stale) for s in listed] == [
        ("OFR_FSI", False, False), ("OFR_FSI_EQUITY_VALUATION", False, False), ("REPO-DVP_AR_OO-P", False, False),
        (NYPD, True, True), (EMPTY, False, None)]
    assert [s.model_dump(exclude={"ended", "stale"}) for s in listed] == [s.model_dump() for s in STORED]


@pytest.mark.parametrize(("days", "ended"), [(0, False), (120, False), (121, True)])
def test_a_series_is_ended_from_121_days_after_its_latest_value(db, monkeypatch, days, ended):
    monkeypatch.setattr(usa_ofr, "today_et", lambda: LATEST + timedelta(days=days))
    assert {s.series_id: s.ended for s in asyncio.run(usa_ofr.usa_ofr_series())}["OFR_FSI"] is ended


def test_an_ended_series_gives_no_rows_and_one_warning_without_a_read(db):
    # NYPD has a stored value in the range, but its latest value is old.
    assert warned(NYPD) == ([], ["NYPD-PD_RP_ABS_GE30-A: ended: last value 2021-12-29; not served"])
    assert db == ["series"]


def test_a_fresh_series_and_a_series_with_no_value_give_no_warning(db):
    assert [v.value for v in warned("OFR_FSI")[0]] == [Decimal("2.14"), Decimal("2.421"), Decimal("2.297")]
    assert warned("OFR_FSI")[1] == [] and warned(EMPTY) == ([], [])
    assert db[-1] == ("indicators.ofr", EMPTY, D1, D3, STFM)


# A sparse weekly series (OFR leaves out a value below its disclosure threshold): on prod 2026-12-21 its last value is
# 2026-10-07. 72 days is not ended, but it is after the shared deadline (the end of the next week + 45 days).
SPARSE, SPARSE_LATEST = "NYPD-PD_SB_AG_TOT-A", date(2026, 10, 7)
SPARSE_DEADLINE = date(2026, 11, 28)


@pytest.fixture
def sparse(db, monkeypatch):
    weekly = _readers.IndicatorSeries(series_id=SPARSE, dataset=STFM, name="Primary dealer securities borrowed: agency",
                                      units="USD millions", frequency="weekly", category="nypd",
                                      first_date=date(2015, 1, 28), latest_date=SPARSE_LATEST)

    async def stored(sql):
        db.append("series")
        return [*STORED, weekly]

    monkeypatch.setattr(usa_ofr._readers, "_indicator_series", stored)
    VALUES[SPARSE] = [(SPARSE_LATEST, "5")]
    yield db
    del VALUES[SPARSE]


@pytest.mark.parametrize(("today", "stale"), [(SPARSE_DEADLINE, False), (SPARSE_DEADLINE + timedelta(days=1), True)])
def test_a_stale_series_that_is_not_ended_gives_no_rows_and_one_warning(sparse, monkeypatch, today, stale):
    assert _readers._deadline(SPARSE_LATEST, "weekly", SPARSE) == SPARSE_DEADLINE
    monkeypatch.setattr(usa_ofr, "today_et", lambda: today)
    (listed,) = [s for s in asyncio.run(usa_ofr.usa_ofr_series()) if s.series_id == SPARSE]
    assert (listed.ended, listed.stale) == (False, stale)
    rows, caught = warned(SPARSE, SPARSE_LATEST, SPARSE_LATEST)
    if stale:
        assert (rows, caught) == ([], [f"{SPARSE}: stale: last value 2026-10-07; not served"])
        assert ("indicators.ofr", SPARSE, SPARSE_LATEST, SPARSE_LATEST, STFM) not in sparse
    else:
        assert ([v.value for v in rows], caught) == ([Decimal("5")], [])
