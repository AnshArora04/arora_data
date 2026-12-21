"""fred() and fred_series(): lookup by id or name, gaps and labels, with the database faked."""
import asyncio
import contextlib
import warnings
from datetime import date
from decimal import Decimal

import pytest

from arora_data import _readers, fred as fr

D1, D2, D3 = date(2026, 11, 6), date(2026, 11, 9), date(2026, 11, 10)


def series(series_id, name, units="Percent", latest=D3, stale=False):
    return fr.FredSeries(series_id=series_id, name=name, units=units, frequency="daily", category="Rates",
                         first_date=D1, latest_date=latest, stale=stale)


STORED = [
    series("DFF", "Effective Fed Funds Rate"),
    series("DFII10", "10-Year TIPS Real Yield"),
    series("TWIN1", "Same Name"),
    series("TWIN2", "Same Name"),
    series("PCE", "Personal Consumption Expenditures", "Billions of Dollars"),
    series("XPCE", "pce"),  # a name that is another series' id
    series("DSWP10", "10-Year Swap Rate", latest=date(2016, 10, 11), stale=True),  # FRED stopped it in 2016
]
VALUES = {
    "DFF": [(D1, "3.88"), (D2, "3.87"), (D3, "3.86")],
    # D2 is a holiday: FRED's "." gap, stored as NULL. The row's own units are older than the latest label.
    "DFII10": [(D1, "1.71"), (D2, None), (D3, "1.69")],
    "DSWP10": [(D1, "3.10")],  # not a real value: a hidden series must not reach it
}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def stored():
        reads.append("series")
        return STORED

    async def read_values(table, key, start, end, dataset=None):
        reads.append((table, key, start, end, dataset))
        return [_readers.Value(date=d, value=None if v is None else Decimal(v), units="Old Units", frequency="daily")
                for d, v in VALUES.get(key, []) if start <= d <= end]

    monkeypatch.setattr(fr, "fred_series", stored)
    monkeypatch.setattr(fr._readers, "_read_values", read_values)
    return reads


def run(name, start=D1, end=D3):
    return asyncio.run(fr.fred(name, start, end))


def test_by_id_oldest_first_with_name_and_units(db):
    assert [(v.series_id, v.name, v.date, v.value, v.units) for v in run("DFF")] == [
        ("DFF", "Effective Fed Funds Rate", d, Decimal(x), "Percent") for d, x in VALUES["DFF"]]
    assert db == ["series", ("macro.observations", "DFF", D1, D3, None)]


def test_an_id_or_name_in_any_case_and_spacing_is_the_same_series(db):
    rows = run("DFF")
    assert run("dff") == run(" Dff ") == run("effective fed funds rate") == run("  EFFECTIVE   Fed funds RATE ") == rows


def test_an_id_reads_once_alongside_the_list_and_a_name_reads_again_by_its_id(db):
    run(" dff ")
    assert db == ["series", ("macro.observations", "DFF", D1, D3, None)]
    db.clear()
    run("effective  fed funds rate")
    assert db == ["series", ("macro.observations", "EFFECTIVE FED FUNDS RATE", D1, D3, None),
                  ("macro.observations", "DFF", D1, D3, None)]


def test_a_null_value_is_left_out_not_filled(db):
    assert [(v.date, v.value) for v in run("dfii10")] == [(D1, Decimal("1.71")), (D3, Decimal("1.69"))]


def test_units_are_the_latest_label_not_the_rows_own(db):
    assert {v.units for v in run("DFII10")} == {"Percent"}


def test_the_range_reaches_the_read_and_end_defaults_to_today_eastern(db, monkeypatch):
    monkeypatch.setattr(fr, "today_et", lambda: D2)
    assert [v.date for v in asyncio.run(fr.fred("DFF", D2))] == [D2]
    assert db[-1] == ("macro.observations", "DFF", D2, D2, None)


def test_an_id_wins_over_a_name_that_spells_it(db):
    run("pce")
    assert db[-1][1] == "PCE"
    assert _readers._resolve("pce", STORED, fr._HINT).series_id == "PCE"
    assert _readers._resolve("Personal consumption expenditures", STORED, fr._HINT).series_id == "PCE"


def test_a_name_two_series_share_raises_naming_both(db):
    with pytest.raises(ValueError, match="names 2 series: use an id, one of TWIN1, TWIN2$"):
        run("same name")
    assert _readers._resolve("twin2", STORED, fr._HINT).series_id == "TWIN2"
    assert len(db) == 2  # the list and the guessed read, nothing after


@pytest.mark.parametrize("bad", ["DGS10", "", "  ", "Effective Fed Funds", None, 5])
def test_an_unknown_series_raises(db, bad):
    with pytest.raises(ValueError, match="is not a stored FRED series: use an id or name from fred_series()"):
        run(bad)
    assert len(db) == 2  # the list and the guessed read, nothing after


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        run("DFF", D3, D1)
    assert db == []


def test_fred_series_is_the_stored_list(db):
    assert asyncio.run(fr.fred_series()) == STORED


def warned(name, start=D1, end=D3):
    """The rows of one call and the text of each warning that it gave."""
    with warnings.catch_warnings(record=True) as caught:
        rows = run(name, start, end)
    return rows, [str(w.message) for w in caught]


def test_a_stale_series_gives_no_rows_and_one_warning(db):
    assert warned("DSWP10") == ([], ["DSWP10: stale: last value 2016-10-11; not served"])
    # The guessed read runs alongside the list; its rows are not served, and there is no second read.
    assert db == ["series", ("macro.observations", "DSWP10", D1, D3, None)]
    assert warned("10-year swap rate") == ([], ["DSWP10: stale: last value 2016-10-11; not served"])
    assert db[2:] == ["series", ("macro.observations", "10-YEAR SWAP RATE", D1, D3, None)]


def test_a_fresh_series_gives_its_rows_and_no_warning(db):
    rows, caught = warned("DFF")
    assert [v.date for v in rows] == [D1, D2, D3] and caught == []


def test_fred_series_gives_the_stale_flag_on_today_eastern(monkeypatch):
    @contextlib.asynccontextmanager
    async def connection():
        yield "conn"

    async def fetch(conn, sql):
        assert (conn, sql) == ("conn", fr._SERIES_SQL)
        return [s.model_dump(exclude={"stale"}) for s in STORED]

    monkeypatch.setattr(fr, "connection", connection)
    monkeypatch.setattr(fr, "fetch", fetch)
    # Wednesday 2026-11-25 is the last fresh day of a daily series with its latest day 2026-11-10: 10 business days
    # after Wednesday 11-11.
    monkeypatch.setattr(fr, "today_et", lambda: date(2026, 11, 25))
    assert asyncio.run(fr.fred_series()) == STORED
    monkeypatch.setattr(fr, "today_et", lambda: date(2026, 11, 26))
    assert all(s.stale for s in asyncio.run(fr.fred_series()))


def test_wrmfns_has_a_release_lag_of_60_days_in_place_of_45(monkeypatch):
    wrmfns = series("WRMFNS", "Retail Money Market Funds (Fed H.6)", "Billions of Dollars", latest=date(2026, 11, 2))

    @contextlib.asynccontextmanager
    async def connection():
        yield "conn"

    async def fetch(conn, sql):
        return [{**wrmfns.model_dump(exclude={"stale"}), "frequency": "weekly"}]

    monkeypatch.setattr(fr, "connection", connection)
    monkeypatch.setattr(fr, "fetch", fetch)
    # 2027-01-08 is 60 days after the next week (2026-11-09) of the week of 2026-11-02 (the Fed H.6 is a monthly
    # release).
    monkeypatch.setattr(fr, "today_et", lambda: date(2027, 1, 8))
    assert [s.stale for s in asyncio.run(fr.fred_series())] == [False]
    monkeypatch.setattr(fr, "today_et", lambda: date(2027, 1, 9))
    assert [s.stale for s in asyncio.run(fr.fred_series())] == [True]
