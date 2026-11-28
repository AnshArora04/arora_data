"""ici() and ici_series(): lookup by id or name, the 2 parts of an id, the filters, the stale flag, and gaps, with the
database faked."""
import asyncio
from datetime import date
from decimal import Decimal

import pytest

from arora_data import _readers, ici

# The ids, names and labels are the labels of indicators.ici. ICI data can't be published, thus every date and value
# here is made up.
TODAY = date(2026, 11, 28)
W1, W2, W3 = date(2026, 11, 4), date(2026, 11, 11), date(2026, 11, 14)


def row(series_id, name, latest, dataset="mmf_assets", frequency="weekly"):
    return {"series_id": series_id, "dataset": dataset, "name": f"MMF total net assets — {name}",
            "units": "USD millions", "frequency": frequency, "category": "Money Market Funds",
            "first_date": date(2026, 1, 7), "latest_date": latest}


STORED = [
    row("all.prime", "All funds — Prime", W3),
    row("institutional.government_treasury_repo", "Institutional — Government — Treasury & Repo", W2),
    row("retail.total", "Retail — Total", W1),
    row("retail.flows", "Retail — Flows", None, dataset="mmf_flows", frequency="monthly"),
]
VALUES = {"retail.total": [(W1, "111"), (W2, None), (W3, "333")]}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def stored():
        reads.append("series")
        return [dict(r) for r in STORED]

    async def read_values(table, key, start, end, dataset=None):
        reads.append((table, key, start, end, dataset))
        return [_readers.Value(date=d, value=None if v is None else Decimal(v), units="Old", frequency="weekly")
                for d, v in VALUES.get(key, []) if start <= d <= end]

    monkeypatch.setattr(ici, "_stored", stored)
    monkeypatch.setattr(ici._readers, "_read_values", read_values)
    monkeypatch.setattr(ici, "today_et", lambda: TODAY)
    return reads


def run(name, start=W1, end=W3):
    return asyncio.run(ici.ici(name, start, end))


def listed(**filters):
    return asyncio.run(ici.ici_series(**filters))


def test_by_id_oldest_first_from_the_ici_table_with_nulls_left_out(db):
    assert [(v.series_id, v.name, v.date, v.value, v.units) for v in run("retail.total")] == [
        ("retail.total", "MMF total net assets — Retail — Total", W1, Decimal("111"), "USD millions"),
        ("retail.total", "MMF total net assets — Retail — Total", W3, Decimal("333"), "USD millions")]
    assert db == ["series", ("indicators.ici", "retail.total", W1, W3, "mmf_assets")]


def test_an_id_or_name_in_any_case_and_spacing_is_the_same_series(db):
    assert run(" RETAIL.Total ") == run("mmf total net assets —  retail — total") == run("retail.total")


@pytest.mark.parametrize("bad", ["retail", "total", "", None, 5])
def test_an_unknown_series_raises_before_any_read(db, bad):
    with pytest.raises(ValueError, match=r"is not a stored ICI series: use an id or name from ici_series\(\)"):
        run(bad)
    assert db == ["series"]


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        run("retail.total", W3, W1)
    assert db == []


def test_the_end_defaults_to_today_eastern(db):
    asyncio.run(ici.ici("retail.total", W1))
    assert db[-1] == ("indicators.ici", "retail.total", W1, TODAY, "mmf_assets")


def test_ici_series_gives_every_series_with_the_parts_of_its_id_and_its_stale_flag(db):
    # Today is 14 days after W3 and 17 days after W2: stale starts after 14 days.
    assert [(s.series_id, s.block, s.fund_category, s.stale) for s in listed()] == [
        ("all.prime", "all", "prime", False), ("institutional.government_treasury_repo", "institutional",
                                               "government_treasury_repo", True),
        ("retail.total", "retail", "total", True), ("retail.flows", "retail", "flows", None)]
    assert [s.model_dump(exclude={"block", "fund_category", "stale"}) for s in listed()] == STORED


def test_ici_series_keeps_one_dataset_or_one_frequency(db):
    assert [s.series_id for s in listed(dataset="mmf_flows")] == ["retail.flows"]
    assert [s.series_id for s in listed(frequency="weekly")] == ["all.prime", "institutional.government_treasury_repo",
                                                                  "retail.total"]
    with pytest.raises(ValueError, match="^'Weekly' is not a stored ICI frequency: use one of monthly, weekly$"):
        listed(frequency="Weekly")
