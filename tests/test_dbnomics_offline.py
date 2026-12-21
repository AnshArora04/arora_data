"""dbnomics() and dbnomics_series(): lookup by id or name, the filters, the country and stale rules, no rows for a
stale series, and gaps, with the database faked."""
import asyncio
import re
import warnings
from datetime import date
from decimal import Decimal

import pytest

from arora_data import _readers, dbnomics

# The ids, datasets and dates are prod values of 2026-11-27, and the names are shortened. The NULL value and the
# weekly series are test cases. TODAY is the last fresh day of US_CLI (latest month 2026-05: 2026-06-30 + 90 days,
# _readers._deadline), thus US_CLI is served and EA_RATE and the WDI series are stale.
CLI, HICP, CBPOL, WDI = "OECD/DSD_STES@DF_CLI", "ECB/HICP", "BIS/WS_CBPOL", "WB/WDI"
US_CLI, EA_HICP, EA_RATE = "USA.M.LI.IX._Z.AA.IX._Z.H", "M.U2.N.000000.4D0.ANR", "M.XM"
TODAY = date(2026, 9, 28)


def series(series_id, dataset, name, units, frequency, category, first, latest):
    return _readers.IndicatorSeries(series_id=series_id, dataset=dataset, name=name, units=units, frequency=frequency,
                                    category=category, first_date=first, latest_date=latest)


STORED = [
    series("A-NY.GDP.MKTP.KD.ZG-WLD", WDI, "Annual – GDP growth (annual %) – World", "percent", "annual", "Growth",
           date(1961, 1, 1), date(2023, 1, 1)),
    series(EA_HICP, HICP, "Monthly – Euro area – HICP - Total – Annual rate of change", "percent", "monthly",
           "Inflation", date(1997, 1, 1), date(2026, 9, 1)),
    series(EA_RATE, CBPOL, " Central bank policy rates - Euro area - Monthly - End of period", "percent", "monthly",
           "Rates", date(1999, 1, 1), date(2025, 6, 1)),
    series(US_CLI, CLI, "United States – Monthly – Composite leading indicator (CLI)", "index", "monthly",
           "Leading Indicators", date(1955, 1, 1), date(2026, 5, 1)),
    series("X.W", "NEW/WEEKLY", None, None, "weekly", None, None, None),
]
M1, M2, M3 = date(2026, 3, 1), date(2026, 4, 1), date(2026, 5, 1)
VALUES = {US_CLI: [(M1, "100.21"), (M2, None), (M3, "100.35")], EA_RATE: [(M1, "2.15"), (M3, "2.15")]}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def stored(sql):
        reads.append("series")
        assert sql is dbnomics._SERIES_SQL
        return STORED

    async def read_values(table, key, start, end, dataset=None):
        reads.append((table, key, start, end, dataset))
        return [_readers.Value(date=d, value=None if v is None else Decimal(v), units="Old", frequency="monthly")
                for d, v in VALUES.get(key, []) if start <= d <= end]

    monkeypatch.setattr(dbnomics._readers, "_indicator_series", stored)
    monkeypatch.setattr(dbnomics._readers, "_read_values", read_values)
    monkeypatch.setattr(dbnomics, "today_et", lambda: TODAY)
    return reads


def run(name, start=M1, end=M3):
    return asyncio.run(dbnomics.dbnomics(name, start, end))


def listed(**filters):
    return asyncio.run(dbnomics.dbnomics_series(**filters))


def warned(name, start=M1, end=M3):
    """The rows of one call and the text of each warning that it gave."""
    with warnings.catch_warnings(record=True) as caught:
        rows = run(name, start, end)
    return rows, [str(w.message) for w in caught]


def test_by_id_oldest_first_with_name_and_latest_units_and_nulls_left_out(db):
    assert [(v.series_id, v.date, v.value, v.units) for v in run(US_CLI)] == [
        (US_CLI, M1, Decimal("100.21"), "index"), (US_CLI, M3, Decimal("100.35"), "index")]
    assert db == ["series", ("indicators.dbnomics", US_CLI, M1, M3, CLI)]


def test_an_id_or_name_in_any_case_and_spacing_is_the_same_series(db):
    assert run(" usa.m.li.ix._z.aa.ix._z.h ") == run("UNITED STATES – Monthly –  Composite leading indicator (CLI)") \
        == run(US_CLI)


@pytest.mark.parametrize("bad", ["USA", "", "CLI", "M.U2", None, 5])
def test_an_unknown_series_raises_before_any_read(db, bad):
    with pytest.raises(ValueError, match=r"is not a stored DBnomics series: use an id or name from dbnomics_series\(\)"):
        run(bad)
    assert db == ["series"]


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        run(US_CLI, M3, M1)
    assert db == []


def test_dbnomics_series_gives_every_stored_series_with_its_country_and_stale_flag(db):
    assert [(s.series_id, s.country, s.stale) for s in listed()] == [
        ("A-NY.GDP.MKTP.KD.ZG-WLD", "WLD", True), (EA_HICP, "U2", False), (EA_RATE, "XM", True),
        (US_CLI, "USA", False), ("X.W", None, None)]
    assert [s.model_dump(exclude={"country", "stale"}) for s in listed()] == [s.model_dump() for s in STORED]


def test_dbnomics_series_keeps_one_dataset_or_one_frequency_or_both(db):
    assert [s.series_id for s in listed(dataset=HICP)] == [EA_HICP]
    assert [s.series_id for s in listed(frequency="monthly")] == [EA_HICP, EA_RATE, US_CLI]
    assert [s.series_id for s in listed(dataset=CLI, frequency="monthly")] == [US_CLI]
    assert listed(dataset=WDI, frequency="monthly") == []


@pytest.mark.parametrize("filters, message", [
    ({"dataset": "OECD"}, "'OECD' is not a stored DBnomics dataset: use one of BIS/WS_CBPOL, ECB/HICP, NEW/WEEKLY,"),
    ({"frequency": "Monthly"}, "'Monthly' is not a stored DBnomics frequency: use one of annual, monthly, weekly"),
])
def test_dbnomics_series_raises_for_a_value_no_stored_series_has(db, filters, message):
    with pytest.raises(ValueError, match="^" + re.escape(message)):
        listed(**filters)


@pytest.mark.parametrize("dataset, series_id, country", [
    (CLI, "G7.M.BCICP.IX._Z.AA.IX._Z.H", "G7"),
    ("AMECO/ZUTN", "EA20.1.0.0.0.ZUTN", "EA20"),
    ("Eurostat/ei_bssi_m_r2", "M.BS-ESI-I.SA.EA20", "EA20"),
    (WDI, "A-NY.GDP.PCAP.CD-CHN", "CHN"),
    ("BIS/WS_DSR", "Q.DE.P", "DE"),
    ("BIS/WS_EER", "M.R.B.XM", "XM"),
    ("ECB/FM", "D.U2.EUR.4F.KR.DFR.LEV", "U2"),
    ("ECB/MNA", "Q.Y.I10.W2.S1.S1.B.B1GQ._Z._Z._Z.EUR.LR.G1", "I10"),
    ("ECB/EXR", "M.E03.EUR.ERC0.A", "EUR"),
    ("ONS/MM23", "D7G7.M", None),
    ("BIS/WS_X", "M", None),
])
def test_country_is_the_area_code_at_its_place_in_the_series_code(dataset, series_id, country):
    assert dbnomics._country(dataset, series_id) == country


# _readers._stale is the old rule, which census keeps; dbnomics uses _readers._overdue (test_readers_offline.py).
@pytest.mark.parametrize("frequency, latest, last_fresh_day", [
    ("monthly", date(2026, 5, 1), date(2026, 10, 29)),   # 2026-07-01 + 120 days
    ("quarterly", date(2026, 4, 1), date(2027, 1, 29)),  # 2026-10-01 + 120 days
    ("annual", date(2025, 1, 1), date(2027, 5, 1)),      # 2027-01-01 + 120 days
    ("daily", date(2026, 10, 31), date(2027, 3, 2)),     # 2026-11-02 + 120 days
    ("weekly", date(2026, 10, 2), date(2027, 2, 13)),    # 2026-10-16 + 120 days
    ("monthly", date(2025, 12, 31), date(2026, 6, 28)),  # 2026-02-28 + 120 days: the day is cut to the month end
])
def test_stale_is_true_from_the_day_after_2_periods_plus_120_days(frequency, latest, last_fresh_day):
    assert _readers._stale(latest, frequency, last_fresh_day) is False
    assert _readers._stale(latest, frequency, date.fromordinal(last_fresh_day.toordinal() + 1)) is True


def test_stale_is_none_without_a_value_or_a_known_frequency():
    assert _readers._stale(None, "monthly", TODAY) is None
    assert _readers._stale(date(2026, 1, 1), "semiannual", TODAY) is None
    assert _readers._stale(date(2026, 1, 1), None, TODAY) is None


def test_a_stale_series_gives_no_rows_and_one_warning_without_a_read(db):
    # EA_RATE has stored values in the range, but its latest value (2025-06-01) is old.
    assert warned(EA_RATE) == ([], ["M.XM: stale: last value 2025-06-01; not served"])
    assert db == ["series"]
    # A range that ends long before today is not served either.
    assert warned(EA_RATE, date(1999, 1, 1), date(1999, 1, 1)) == (
        [], ["M.XM: stale: last value 2025-06-01; not served"])
    # Each call warns with a UserWarning, also the same call again: warnings.warn would show it once per line.
    with warnings.catch_warnings(record=True) as caught:
        run(EA_RATE)
        run(EA_RATE)
    assert [w.category for w in caught] == [UserWarning] * 2
    # dbnomics_series() still gives the stale series.
    assert [s.series_id for s in listed() if s.stale] == ["A-NY.GDP.MKTP.KD.ZG-WLD", EA_RATE]


def test_a_fresh_series_gives_its_rows_with_no_warning_and_no_stale_field(db):
    rows, caught = warned(US_CLI)
    assert caught == []
    assert rows == [_readers.IndicatorValue(series_id=US_CLI, name=STORED[3].name, date=d, value=Decimal(x),
                                            units="index") for d, x in ((M1, "100.21"), (M3, "100.35"))]
    assert "stale" not in rows[0].model_dump()


def test_a_series_with_an_unknown_frequency_has_stale_none_and_is_served(db, monkeypatch):
    semi = series("S.X", "NEW/SEMI", "Semiannual – test", "index", "semiannual", None, M1, date(2001, 1, 1))

    async def stored(sql):
        return [*STORED, semi]

    monkeypatch.setattr(dbnomics._readers, "_indicator_series", stored)
    monkeypatch.setitem(VALUES, "S.X", [(M1, "1.5"), (M3, "1.7")])
    assert [s.stale for s in listed() if s.series_id == "S.X"] == [None]
    assert [(v.series_id, v.value) for v in warned("S.X")[0]] == [("S.X", Decimal("1.5")), ("S.X", Decimal("1.7"))]


def test_end_is_today_by_default(db):
    assert [v.date for v in asyncio.run(dbnomics.dbnomics(US_CLI, M1))] == [M1, M3]
    assert db == ["series", ("indicators.dbnomics", US_CLI, M1, TODAY, CLI)]


def test_an_ecb_series_with_a_release_lag_is_served_for_180_days_after_its_next_quarter(db, monkeypatch):
    resr = series("Q.U2._T.N._TR.TVAL.4D0.TB.N.IX", "ECB/RESR", "Quarterly – Euro area – Residential property",
                  "index", "quarterly", None, date(2000, 1, 1), date(2026, 4, 1))

    async def stored(sql):
        return [*STORED, resr]

    monkeypatch.setattr(dbnomics._readers, "_indicator_series", stored)
    monkeypatch.setitem(VALUES, resr.series_id, [(date(2026, 4, 1), "101.2")])
    # 2027-03-29 is 180 days after the end of the next quarter (Q3 2026, 2026-09-30), the last fresh day.
    monkeypatch.setattr(dbnomics, "today_et", lambda: date(2027, 3, 29))
    assert [s.stale for s in listed() if s.series_id == resr.series_id] == [False]
    rows, caught = warned(resr.series_id, date(2026, 1, 1), date(2027, 3, 29))
    assert [(v.date, v.value) for v in rows] == [(date(2026, 4, 1), Decimal("101.2"))] and caught == []
    monkeypatch.setattr(dbnomics, "today_et", lambda: date(2027, 3, 30))
    assert warned(resr.series_id, date(2026, 1, 1), date(2027, 3, 30)) == (
        [], [f"{resr.series_id}: stale: last value 2026-04-01; not served"])
