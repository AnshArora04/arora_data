"""usa_usda() and usa_usda_series(): lookup by id or name, the dataset and frequency filters, and gaps, with the database
faked."""
import asyncio
import re
import warnings
from datetime import date
from decimal import Decimal

import pytest

from arora_data import _readers, usa_usda

# The labels and values are prod rows of 2026-11-27. The NULL corn price for 2024 (prod: 4.26) and the monthly
# series are test cases: prod has neither on that day.
CORN, HOGS = "usda/corn", "usda/hogs"
CORN_PRICE = "CORN, GRAIN - PRICE RECEIVED, MEASURED IN $ / BU"
CORN_YIELD = "CORN, GRAIN - YIELD, MEASURED IN BU / ACRE"
HOG_INVENTORY = "HOGS - INVENTORY"
CORN_MONTHLY = "CORN, GRAIN - PRICE RECEIVED, MEASURED IN $ / BU|MONTHLY"


def series(series_id, dataset, name, units, frequency, category, first, latest):
    return _readers.IndicatorSeries(series_id=series_id, dataset=dataset, name=name, units=units,
                                    frequency=frequency, category=category, first_date=first, latest_date=latest)


STORED = [
    series(CORN_PRICE, CORN, "Corn price received", "$/BU", "annual", "Agriculture — Crops",
           date(1996, 1, 1), date(2025, 1, 1)),
    series(CORN_MONTHLY, CORN, "Corn price received, monthly", "$/BU", "monthly", "Agriculture — Crops",
           date(1908, 8, 1), date(2026, 10, 1)),
    series(CORN_YIELD, CORN, "Corn yield", "BU/ACRE", "annual", "Agriculture — Crops",
           date(1866, 1, 1), date(2026, 1, 1)),
    series(HOG_INVENTORY, HOGS, "Hog inventory", "HEAD", "annual", "Agriculture — Livestock",
           date(2024, 1, 1), date(2025, 1, 1)),
]
# Not in STORED: the one stale series on prod on 2026-12-20 (NASS gave it for 1990 to 1999), stale from 2002-07-01
# (2000-12-31 + 18 months), and a point_in_time series with an old latest date, which has stale None.
OLD_ID = "WHEAT - YIELD, MEASURED IN BU / ACRE | SEP FORECAST"
OLD = series(OLD_ID, "usda/wheat_yield_forecast", "Wheat yield forecast (Sep)", "BU/ACRE", "annual",
             "Agriculture — Crops", date(1990, 1, 1), date(1999, 1, 1))
PIT_ID = "HOGS - INVENTORY | POINT IN TIME"
PIT = series(PIT_ID, "usda/hogs_inventory", "Hog inventory, survey dates", "HEAD", "point_in_time",
             "Agriculture — Livestock", date(1866, 1, 1), date(1990, 12, 1))
TODAY = date(2026, 12, 20)
Y1, Y2, Y3 = date(2023, 1, 1), date(2024, 1, 1), date(2025, 1, 1)
VALUES = {
    CORN_PRICE: [(Y1, "5.95"), (Y2, None), (Y3, "4.29")],
    HOG_INVENTORY: [(Y2, "75075400"), (Y3, "75414700")],
}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def stored(sql):
        reads.append("series")
        assert sql is usa_usda._SERIES_SQL
        return STORED

    async def read_values(table, key, start, end, dataset=None):
        reads.append((table, key, start, end, dataset))
        return [_readers.Value(date=d, value=None if v is None else Decimal(v), units="Old Units", frequency="annual")
                for d, v in VALUES.get(key, []) if start <= d <= end]

    monkeypatch.setattr(usa_usda._readers, "_indicator_series", stored)
    monkeypatch.setattr(usa_usda._readers, "_read_values", read_values)
    monkeypatch.setattr(usa_usda._readers, "today_et", lambda: TODAY)
    return reads


def run(name, start=Y1, end=Y3):
    return asyncio.run(usa_usda.usa_usda(name, start, end))


def ids(**filters):
    return [s.series_id for s in asyncio.run(usa_usda.usa_usda_series(**filters))]


def test_by_id_oldest_first_with_name_and_latest_units_and_nulls_left_out(db):
    assert [(v.series_id, v.name, v.date, v.value, v.units) for v in run(CORN_PRICE)] == [
        (CORN_PRICE, "Corn price received", Y1, Decimal("5.95"), "$/BU"),
        (CORN_PRICE, "Corn price received", Y3, Decimal("4.29"), "$/BU")]
    assert db == ["series", ("indicators.usda", CORN_PRICE, Y1, Y3, CORN)]


def test_an_id_or_name_in_any_case_and_spacing_is_the_same_series(db):
    rows = run(HOG_INVENTORY)
    assert run("  hogs - inventory ") == run("HOG   inventory") == rows
    assert [(v.date, v.value) for v in rows] == [(Y2, Decimal("75075400")), (Y3, Decimal("75414700"))]
    assert db[-1] == ("indicators.usda", HOG_INVENTORY, Y1, Y3, HOGS)


def test_the_range_reaches_the_read_and_end_defaults_to_today_eastern(db, monkeypatch):
    monkeypatch.setattr(usa_usda._readers, "today_et", lambda: Y2)
    assert [v.date for v in asyncio.run(usa_usda.usa_usda(HOG_INVENTORY, Y2))] == [Y2]
    assert db[-1] == ("indicators.usda", HOG_INVENTORY, Y2, Y2, HOGS)


@pytest.mark.parametrize("bad", ["CORN", "", "Corn price", "corn, grain - price received", None, 5])
def test_an_unknown_series_raises_before_any_read(db, bad):
    with pytest.raises(ValueError, match=r"is not a stored USDA series: use an id or name from usa_usda_series\(\)"):
        run(bad)
    assert db == ["series"]


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        run(CORN_PRICE, Y3, Y1)
    assert db == []


def test_usda_series_gives_every_stored_series_without_a_filter(db):
    assert ids() == [s.series_id for s in STORED]


def test_usda_series_keeps_one_dataset_or_one_frequency_or_both(db):
    assert ids(dataset=CORN) == [CORN_PRICE, CORN_MONTHLY, CORN_YIELD]
    assert ids(frequency="annual") == [CORN_PRICE, CORN_YIELD, HOG_INVENTORY]
    assert ids(dataset=CORN, frequency="monthly") == [CORN_MONTHLY]
    # Both values are stored, but no series has both: no error.
    assert ids(dataset=HOGS, frequency="monthly") == []


@pytest.mark.parametrize("filters, message", [
    ({"dataset": "usda/barley"}, "'usda/barley' is not a stored USDA dataset: use one of usda/corn, usda/hogs"),
    ({"frequency": "Annual"}, "'Annual' is not a stored USDA frequency: use one of annual, monthly"),
    ({"frequency": "daily", "dataset": CORN}, "'daily' is not a stored USDA frequency"),
])
def test_usda_series_raises_for_a_value_no_stored_series_has(db, filters, message):
    with pytest.raises(ValueError, match="^" + re.escape(message)):
        asyncio.run(usa_usda.usa_usda_series(**filters))


def warned(name, start=Y1, end=Y3):
    """The rows of one call and the text of each warning that it gave."""
    with warnings.catch_warnings(record=True) as caught:
        rows = run(name, start, end)
    return rows, [str(w.message) for w in caught]


def test_a_stale_series_gives_no_rows_and_one_warning_without_a_read(db, monkeypatch):
    monkeypatch.setitem(globals(), "STORED", [*STORED, OLD])
    monkeypatch.setitem(VALUES, OLD_ID, [(date(1999, 1, 1), "42.3")])
    assert warned(OLD_ID, date(1990, 1, 1)) == ([], [f"{OLD_ID}: stale: last value 1999-01-01; not served"])
    assert db == ["series"]


def test_a_fresh_series_and_a_series_with_stale_none_give_their_rows_and_no_warning(db, monkeypatch):
    rows, caught = warned(CORN_PRICE)
    assert [v.date for v in rows] == [Y1, Y3] and caught == []
    monkeypatch.setitem(globals(), "STORED", [*STORED, PIT])
    monkeypatch.setitem(VALUES, PIT_ID, [(date(1990, 12, 1), "53788000")])
    assert [s.stale for s in asyncio.run(usa_usda.usa_usda_series()) if s.series_id == PIT_ID] == [None]
    rows, caught = warned(PIT_ID, date(1990, 1, 1))
    assert [(v.date, v.value) for v in rows] == [(date(1990, 12, 1), Decimal("53788000"))] and caught == []


def test_usda_series_gives_the_stale_flag_on_today_eastern(db, monkeypatch):
    monkeypatch.setitem(globals(), "STORED", [*STORED, OLD, PIT])
    monkeypatch.setattr(_readers, "today_et", lambda: date(2002, 6, 30))
    assert asyncio.run(usa_usda.usa_usda_series()) == [
        usa_usda.UsdaSeries(**s.model_dump(), stale=None if s is PIT else False) for s in STORED]
    monkeypatch.setattr(_readers, "today_et", lambda: date(2002, 7, 1))
    assert [s.series_id for s in asyncio.run(usa_usda.usa_usda_series()) if s.stale] == [OLD_ID]
