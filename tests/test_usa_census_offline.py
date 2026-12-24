"""usa_census() and usa_census_series(): lookup by id or name, the dataset argument for an id in two datasets, the filters,
the table of each series, the ended and stale flags, no rows for an ended or a stale series, and gaps, with the
database faked."""
import asyncio
import re
import warnings
from datetime import date
from decimal import Decimal

import pytest

from arora_data import _readers, usa_census

# The ids, tables, datasets, labels and dates are prod values of 2026-11-27. The NULL value is a test case. On TODAY,
# the ASM series are ended, the BDS EMP (latest 2022) is stale, and PP0001 and the trade series are served.
ASM, BDS, EXPORTS, IMPORTS = "census/asm", "census/bds", "census/intltrade_exports_enduse", "census/intltrade_imports_enduse"
GOVS = "census/govs_pension"
TODAY = date(2026, 11, 27)


def row(table, series_id, dataset, name, units, frequency, category, first, latest):
    return {"table": f"indicators.census_{table}", "series_id": series_id, "dataset": dataset, "name": name,
            "units": units, "frequency": frequency, "category": category, "first_date": first, "latest_date": latest}


STORED = [
    row("asm", "EMP", ASM, "Number of employees", "count", "annual", "Manufacturing (ASM)",
        date(2002, 1, 1), date(2021, 1, 1)),
    row("asm", "VALADD", ASM, "Value added", "USD millions", "annual", "Manufacturing (ASM)",
        date(2002, 1, 1), date(2021, 1, 1)),
    row("bds", "EMP", BDS, "Number of employees", "count", "annual", "Business Dynamics",
        date(1978, 1, 1), date(2022, 1, 1)),
    row("govs", "PP0001", GOVS, "Total contributions", "USD millions", "annual", "Public Pensions",
        date(2012, 1, 1), date(2025, 1, 1)),
    row("intltrade", "0", EXPORTS, "Exports: Foods, feeds & beverages", "USD millions", "monthly",
        "International Trade", date(2013, 1, 1), date(2026, 9, 1)),
    row("intltrade", "0", IMPORTS, "Imports: Foods, feeds & beverages", "USD millions", "monthly",
        "International Trade", date(2013, 1, 1), date(2026, 9, 1)),
]
Y1, Y2, Y3 = date(2019, 1, 1), date(2020, 1, 1), date(2021, 1, 1)
M1, M2, M3 = date(2026, 7, 1), date(2026, 8, 1), date(2026, 9, 1)
VALUES = {
    ("indicators.census_asm", "VALADD"): [(Y1, "2601937.299"), (Y2, None), (Y3, "2866714.637")],
    ("indicators.census_govs", "PP0001"): [(Y1, "201377.6"), (Y2, None), (Y3, "230456.1")],
    ("indicators.census_asm", "EMP"): [(Y3, "11000000")],
    ("indicators.census_bds", "EMP"): [(Y3, "130000000")],
    ("indicators.census_intltrade", "0"): [(M1, "17607.785291"), (M2, "17969.301781"), (M3, "17121.334174")],
}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def stored():
        reads.append("series")
        return [dict(r) for r in STORED]

    async def read_values(table, key, start, end, dataset=None):
        reads.append((table, key, start, end, dataset))
        return [_readers.Value(date=d, value=None if v is None else Decimal(v), units="Old", frequency="annual")
                for d, v in VALUES.get((table, key), []) if start <= d <= end]

    monkeypatch.setattr(usa_census, "_stored", stored)
    monkeypatch.setattr(usa_census._readers, "_read_values", read_values)
    monkeypatch.setattr(usa_census, "today_et", lambda: TODAY)
    return reads


def run(name, start=Y1, end=Y3, dataset=None):
    return asyncio.run(usa_census.usa_census(name, start, end, dataset))


def listed(**filters):
    return asyncio.run(usa_census.usa_census_series(**filters))


def warned(name, dataset=None):
    """The rows of one call and the text of each warning that it gave."""
    with warnings.catch_warnings(record=True) as caught:
        rows = run(name, dataset=dataset)
    return rows, [str(w.message) for w in caught]


def test_by_id_oldest_first_from_the_series_table_with_nulls_left_out(db):
    assert warned("PP0001") == ([
        usa_census.CensusValue(series_id="PP0001", name="Total contributions", date=Y1, value=Decimal("201377.6"),
                           units="USD millions"),
        usa_census.CensusValue(series_id="PP0001", name="Total contributions", date=Y3, value=Decimal("230456.1"),
                           units="USD millions")], [])
    assert db == ["series", ("indicators.census_govs", "PP0001", Y1, Y3, GOVS)]


def test_an_id_or_name_in_any_case_and_spacing_is_the_same_series(db):
    assert run(" pp0001 ") == run("TOTAL   contributions") == run("PP0001")


def test_an_ended_or_a_stale_series_gives_no_rows_and_one_warning_without_a_read(db):
    # VALADD and the BDS EMP have stored values in the range.
    assert warned("VALADD") == ([], ["VALADD: ended: last value 2021-01-01; not served"])
    assert warned("emp", dataset=BDS) == ([], ["EMP: stale: last value 2022-01-01; not served"])
    assert warned("EMP", dataset=ASM) == ([], ["EMP: ended: last value 2021-01-01; not served"])
    assert db == ["series"] * 3
    # usa_census_series() still gives them with their flags.
    assert [(s.series_id, s.ended, s.stale) for s in listed() if s.ended or s.stale] == [
        ("EMP", True, None), ("VALADD", True, None), ("EMP", False, True)]


@pytest.mark.parametrize("name", ["EMP", "number of employees"])
def test_an_id_or_name_of_two_datasets_needs_the_dataset(db, name):
    with pytest.raises(ValueError, match=f"^{re.escape(repr(name))} is a series of 2 datasets: give dataset=, one of "
                                         "census/asm, census/bds$"):
        run(name)
    assert db == ["series"]
    # dataset= picks one of the 2 series. Both are not served on TODAY, thus the warning shows which one it picked.
    assert warned(name, dataset=BDS) == ([], ["EMP: stale: last value 2022-01-01; not served"])
    assert warned(name, dataset=ASM) == ([], ["EMP: ended: last value 2021-01-01; not served"])


def test_an_end_use_code_reads_the_trade_table_in_the_given_dataset(db):
    rows = run("0", M1, M3, dataset=IMPORTS)
    assert [(v.name, v.date) for v in rows] == [("Imports: Foods, feeds & beverages", d) for d in (M1, M2, M3)]
    assert db[-1] == ("indicators.census_intltrade", "0", M1, M3, IMPORTS)


@pytest.mark.parametrize("bad", ["VALUE", "", "JOB_CREATION_RATE", "7", None, 5])
def test_an_unknown_series_raises_before_any_read(db, bad):
    with pytest.raises(ValueError, match=r"is not a stored Census series: use an id or name from usa_census_series\(\)"):
        run(bad)
    assert db == ["series"]


def test_an_unknown_dataset_raises_before_any_read(db):
    with pytest.raises(ValueError, match="^'census/abs' is not a stored Census dataset: use one of census/asm, "):
        run("EMP", dataset="census/abs")
    assert db == ["series"]


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        run("VALADD", Y3, Y1)
    assert db == []


def test_the_end_defaults_to_today_eastern(db):
    asyncio.run(usa_census.usa_census("PP0001", Y1))
    assert db[-1] == ("indicators.census_govs", "PP0001", Y1, TODAY, GOVS)


def test_census_series_gives_every_series_with_its_table_and_ended_and_stale_flags(db):
    assert [(s.table, s.dataset, s.series_id, s.ended, s.stale) for s in listed()] == [
        ("indicators.census_asm", ASM, "EMP", True, None), ("indicators.census_asm", ASM, "VALADD", True, None),
        ("indicators.census_bds", BDS, "EMP", False, True), ("indicators.census_govs", GOVS, "PP0001", False, False),
        ("indicators.census_intltrade", EXPORTS, "0", False, False),
        ("indicators.census_intltrade", IMPORTS, "0", False, False)]
    assert [s.model_dump(exclude={"ended", "stale"}) for s in listed()] == STORED


@pytest.mark.parametrize(("dataset", "latest", "today", "stale"), [
    (BDS, date(2023, 1, 1), date(2026, 12, 1), False), (BDS, date(2021, 1, 1), date(2026, 12, 1), True),
    (BDS, date(2022, 1, 1), date(2026, 12, 1), True), (BDS, date(2023, 1, 1), date(2027, 5, 1), False),
    (BDS, date(2023, 1, 1), date(2027, 5, 2), True), (GOVS, date(2023, 1, 1), date(2026, 12, 1), True)])
def test_bds_has_2_years_more_for_publication_than_the_other_datasets(db, monkeypatch, dataset, latest, today, stale):
    # On 2026-12-01 the newest BDS year on the Census API is 2023. Its last fresh day is 2023 + 2 years + 850 days.
    # An annual pension series with the same date is stale (120 days).
    async def stored():
        return [row("bds", "EMP", dataset, "Number of employees", "count", "annual", "Business Dynamics",
                    date(1978, 1, 1), latest)]
    monkeypatch.setattr(usa_census, "_stored", stored)
    monkeypatch.setattr(usa_census, "today_et", lambda: today)
    assert [s.stale for s in listed()] == [stale]


def test_census_series_keeps_one_dataset_or_one_frequency_or_both(db):
    assert [(s.dataset, s.series_id) for s in listed(dataset=BDS)] == [(BDS, "EMP")]
    assert [s.dataset for s in listed(frequency="monthly")] == [EXPORTS, IMPORTS]
    assert listed(dataset=ASM, frequency="monthly") == []
    with pytest.raises(ValueError, match="^'Annual' is not a stored Census frequency: use one of annual, monthly$"):
        listed(frequency="Annual")
