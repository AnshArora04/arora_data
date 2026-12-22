"""cftc_cot() and cftc_cot_series(): lookup by contract code, the dataset argument for a code in two datasets, the
filter, the stale flag, no rows for a stale contract, and the rows of each trader group, with the database faked."""
import asyncio
import re
import sys
import warnings
from datetime import date
from decimal import Decimal

import pytest

from arora_data import cftc_cot

# The codes and datasets are prod labels of 2026-11-28. The dates and positions are made up.
LEGACY, DISAGG = "cot_legacy_futures", "cot_disaggregated_futures"
TODAY = date(2026, 11, 28)
T1, T2 = date(2026, 11, 3), date(2026, 11, 10)


def contract(dataset, code, first, latest):
    return {"dataset": dataset, "contract": code, "first_date": first, "latest_date": latest}


STORED = [
    contract(DISAGG, "001602", date(2006, 6, 13), T2),
    contract(LEGACY, "001601", date(1986, 1, 15), date(1997, 12, 30)),
    contract(LEGACY, "001602", date(1998, 1, 6), T2),
    contract(LEGACY, "00160F", date(2018, 5, 8), date(2022, 2, 22)),
    contract(LEGACY, "13874A", date(2010, 1, 5), date(2026, 11, 7)),
]


NEW = ["traders", "traders_long", "traders_short", "traders_spread", "rept_traders_long", "rept_traders_short",
       *(f"top{n}_{kind}_{side}" for n in (4, 8) for kind in ("gross", "net") for side in ("long", "short"))]


def position(day, group, long=None, short=None, spread=None, open_interest=None, rept_long=None, **new):
    return {"date": day, "group": group, "long": long, "short": short, "spread": spread,
            "open_interest": open_interest, "rept_long": rept_long, **dict.fromkeys(NEW), **new}


POSITIONS = {
    (LEGACY, "001602"): [position(T1, "commercial", Decimal("100"), Decimal("200")),
                         position(T1, "total", open_interest=Decimal("900"), rept_long=Decimal("800")),
                         position(T2, "noncommercial", Decimal("10"), Decimal("20"), Decimal("30"))],
    (LEGACY, "13874A"): [position(T1, "total", open_interest=Decimal("5"))],
    (LEGACY, "00160F"): [position(T1, "total", open_interest=Decimal("7"))],
}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def stored(dataset):
        reads.append(("series", dataset))
        return [dict(r) for r in STORED if r["dataset"] == dataset]

    async def reports(code):
        reads.append(("contract", code))
        held = {r["dataset"]: r for r in STORED if r["contract"] == code}
        return [{"dataset": d, "contract": code, "latest_date": held[d]["latest_date"] if d in held else None}
                for d in (DISAGG, LEGACY)]

    async def positions(dataset, code, start, end):
        reads.append((dataset, code, start, end))
        return [dict(p) for p in POSITIONS.get((dataset, code), []) if start <= p["date"] <= end]

    monkeypatch.setattr(cftc_cot, "_stored", stored)
    monkeypatch.setattr(cftc_cot, "_reports", reports)
    monkeypatch.setattr(cftc_cot, "_positions", positions)
    monkeypatch.setattr(cftc_cot, "today_et", lambda: TODAY)
    return reads


def run(code, start=T1, end=T2, dataset=None):
    return asyncio.run(cftc_cot.cftc_cot(code, start, end, dataset))


def listed(dataset=None):
    return asyncio.run(cftc_cot.cftc_cot_series(dataset))


def test_a_code_gives_each_group_of_each_report_with_none_for_a_field_it_has_not(db):
    rows = run("001602", dataset=LEGACY)
    assert [(r.contract, r.dataset, r.date, r.group, r.long, r.short, r.spread, r.open_interest, r.rept_long)
            for r in rows] == [
        ("001602", LEGACY, T1, "commercial", Decimal("100"), Decimal("200"), None, None, None),
        ("001602", LEGACY, T1, "total", None, None, None, Decimal("900"), Decimal("800")),
        ("001602", LEGACY, T2, "noncommercial", Decimal("10"), Decimal("20"), Decimal("30"), None, None)]
    assert db == [("contract", "001602"), (LEGACY, "001602", T1, T2)]  # never the list of all contracts


def test_a_code_in_any_case_and_spacing_is_the_same_contract_with_its_stored_spelling(db):
    assert run(" 13874a ") == run("13874A")
    assert db[-1] == (LEGACY, "13874A", T1, T2)


def test_a_code_of_two_datasets_needs_the_dataset(db):
    with pytest.raises(ValueError, match=f"^'001602' is a contract of 2 datasets: give dataset=, one of {DISAGG}, "
                                         f"{LEGACY}$"):
        run("001602")
    assert db == [("contract", "001602")]
    run("001602", dataset=DISAGG)
    assert db[-1] == (DISAGG, "001602", T1, T2)


@pytest.mark.parametrize("bad", ["1602", "001603", "", None, 5])
def test_an_unknown_code_raises_before_any_read(db, bad):
    with pytest.raises(ValueError, match=re.escape("is not a stored CFTC contract code: use a code from "
                                                   "cftc_cot_series(), such as 001602")):
        run(bad)
    assert db == [("contract", bad if isinstance(bad, str) else "")]


def test_a_code_of_another_dataset_is_unknown_in_the_given_dataset(db):
    with pytest.raises(ValueError, match="is not a stored CFTC contract code"):
        run("001601", dataset=DISAGG)
    with pytest.raises(ValueError, match=f"^'cot_tff_futures' is not a stored CFTC dataset: use one of {DISAGG}, "
                                         f"{LEGACY}$"):
        run("001602", dataset="cot_tff_futures")


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        run("001601", T2, T1)
    assert db == []


def test_the_end_defaults_to_today_eastern(db):
    asyncio.run(cftc_cot.cftc_cot("13874A", T1))
    assert db[-1] == (LEGACY, "13874A", T1, TODAY)


def test_a_stale_contract_gives_no_rows_and_one_warning_without_a_read(db):
    # 00160F has a stored row in the range, but its latest report is from 2022.
    with warnings.catch_warnings(record=True) as caught:
        assert run("00160f") == []
    assert [str(w.message) for w in caught] == ["00160F: stale: last value 2022-02-22; not served"]
    assert db == [("contract", "00160F")]
    with warnings.catch_warnings(record=True) as caught:
        assert run("13874A")
    assert caught == []


def test_cftc_cot_series_gives_each_contract_with_its_dates_and_stale_flag(db):
    # Stale starts after 365 days without a report: 001601 ended in 1997 and 00160F in 2022.
    assert [(s.dataset, s.contract, s.stale) for s in listed()] == [
        (DISAGG, "001602", False), (LEGACY, "001601", True), (LEGACY, "001602", False), (LEGACY, "00160F", True),
        (LEGACY, "13874A", False)]
    assert [s.model_dump(exclude={"stale"}) for s in listed()] == STORED


def test_cftc_cot_series_keeps_one_dataset(db):
    assert [s.contract for s in listed(LEGACY)] == ["001601", "001602", "00160F", "13874A"]
    assert db == [("contract", ""), ("series", LEGACY)]  # no probe of the other datasets
    with pytest.raises(ValueError, match=f"^'cot_tff_futures' is not a stored CFTC dataset: use one of {DISAGG}, "
                                         f"{LEGACY}$"):
        listed("cot_tff_futures")


def test_a_contract_is_stale_only_after_365_days_without_a_report(db, monkeypatch):
    # QA (2026-12-20): many contracts come back after a gap of more than 21 days, up to 518 days.
    gap = {"0100D1": 100, "0400D1": 400, "0365D1": 365, "0366D1": 366}
    rows = [contract(LEGACY, code, date(2010, 1, 5), date.fromordinal(TODAY.toordinal() - days))
            for code, days in gap.items()]

    monkeypatch.setattr(sys.modules[__name__], "STORED", rows)
    assert {s.contract: s.stale for s in listed()} == {"0100D1": False, "0400D1": True, "0365D1": False, "0366D1": True}
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert run("0400D1") == []
        run("0100D1")
    assert [str(w.message) for w in caught] == ["0400D1: stale: last value 2025-10-24; not served"]


def test_the_trader_counts_and_ratios_are_served_as_stored(db, monkeypatch):
    values = {name: n if "traders" in name else Decimal(n) / 2 for n, name in enumerate(NEW, 1)}
    monkeypatch.setitem(POSITIONS, (LEGACY, "13874A"), [position(T1, "total", **values), position(T2, "total")])
    new, old = run("13874A")
    assert {name: getattr(new, name) for name in NEW} == values
    assert {type(getattr(new, name)) for name in NEW} == {int, Decimal}
    assert {getattr(old, name) for name in NEW} == {None}  # a report before 2026-06-16


def test_the_datasets_are_read_at_the_same_time(db, monkeypatch):
    open_reads = []

    async def stored(dataset):
        open_reads.append(dataset)
        await asyncio.sleep(0)
        assert open_reads == [DISAGG, LEGACY]  # the second read starts before the first one ends
        return [dict(r) for r in STORED if r["dataset"] == dataset]

    monkeypatch.setattr(cftc_cot, "_stored", stored)
    assert [(s.dataset, s.contract) for s in listed()] == [(r["dataset"], r["contract"]) for r in STORED]
