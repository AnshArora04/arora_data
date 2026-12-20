"""cftc_contracts(): the SQL, the latest flag, the dataset filter, the search on the code and the names, the errors
and the notebook, with the database faked."""
import asyncio
import json
from datetime import date
from pathlib import Path

import pytest

from arora_data import cftc_contracts as cc

NOTEBOOK = Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "panels" / "function_cftc_contracts.ipynb"
LEGACY, DISAGG, TFF = "cot_legacy_futures", "cot_disaggregated_futures", "cot_tff_futures"
NAMES = ("market_and_exchange_names", "contract_market_name", "commodity_name", "contract_units",
         "commodity_group_name", "commodity_subgroup_name")


def version(dataset, code, first, last, *text):
    return {"dataset": dataset, "contract": code, **dict(zip(NAMES, text, strict=True)), "first_date": first,
            "last_date": last}


# Prod rows of 2026-12-20 (CFTC data is in the public domain), in the order of the SQL. In 133742 the text changes and
# then changes back: its latest version is not the version with the latest first_date.
WHEAT = ("(CONTRACTS OF 5,000 BUSHELS)", "AGRICULTURE", "GRAINS")
WTI = ("WTI-PHYSICAL", "CRUDE OIL", "(CONTRACTS OF 1,000 BARRELS)", "NATURAL RESOURCES", "PETROLEUM AND PRODUCTS")
SPX = ("E-MINI S&P 500", "S&P BROAD BASED STOCK INDICES")
STORED = [
    version(DISAGG, "001602", date(2006, 6, 13), date(2013, 12, 10), "WHEAT - CHICAGO BOARD OF TRADE", "WHEAT-SRW",
            "WHEAT", *WHEAT),
    version(DISAGG, "001602", date(2013, 12, 17), date(2026, 12, 16), "WHEAT-SRW - CHICAGO BOARD OF TRADE",
            "WHEAT-SRW", "WHEAT", *WHEAT),
    version(LEGACY, "063731", date(1994, 8, 16), date(1995, 4, 4), "CHEDDAR CHEESE - COFFEE, SUGAR & COCOA EXCHANGE",
            "CHEDDAR CHEESE", "CHEESE", None, "AGRICULTURE", "DAIRY PRODUCTS"),
    version(LEGACY, "067651", date(1986, 1, 15), date(2000, 2, 1),
            "CRUDE OIL, LIGHT 'SWEET' - NEW YORK MERCANTILE EXCHANGE", *WTI),
    version(LEGACY, "067651", date(2000, 2, 8), date(2022, 2, 1),
            "CRUDE OIL, LIGHT SWEET - NEW YORK MERCANTILE EXCHANGE", *WTI),
    version(LEGACY, "067651", date(2022, 2, 8), date(2026, 12, 16),
            "WTI-PHYSICAL - NEW YORK MERCANTILE EXCHANGE", *WTI),
    version(LEGACY, "133742", date(2021, 5, 4), date(2026, 12, 16), "MICRO BITCOIN - CHICAGO MERCANTILE EXCHANGE",
            "MICRO BITCOIN", "BITCOIN", "(Bitcoin X $0.10)", "FINANCIAL INSTRUMENTS", "DIGITAL ASSET (NON-MAJOR)"),
    version(LEGACY, "133742", date(2025, 8, 12), date(2026, 1, 20), "MICRO BITCOIN - CHICAGO MERCANTILE EXCHANGE",
            "MICRO BITCOIN", "OTHER CRYPTO/DIGITAL ASSET (NON-MAJOR)", "(Bitcoin X $0.10)", "FINANCIAL INSTRUMENTS",
            "DIGITAL ASSET (NON-MAJOR)"),
    version(TFF, "13874A", date(2006, 6, 13), date(2014, 12, 30),
            "E-MINI S&P 500 STOCK INDEX - CHICAGO MERCANTILE EXCHANGE", *SPX, "'($50 X S&P 500 INDEX)'", None, None),
    version(TFF, "13874A", date(2015, 1, 6), date(2022, 2, 1),
            "E-MINI S&P 500 STOCK INDEX - CHICAGO MERCANTILE EXCHANGE", *SPX, "($50 X S&P 500 INDEX)", None, None),
    version(TFF, "13874A", date(2022, 2, 8), date(2026, 12, 16), "E-MINI S&P 500 - CHICAGO MERCANTILE EXCHANGE", *SPX,
            "($50 X S&P 500 INDEX)", None, None),
]
LATEST = [False, True, True, False, False, True, True, False, False, False, True]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def stored():
        reads.append("read")
        return [dict(r) for r in STORED]

    monkeypatch.setattr(cc, "_stored", stored)
    return reads


def run(dataset=None, search=None):
    return asyncio.run(cc.cftc_contracts(dataset, search))


def picked(rows):
    return [(r.dataset, r.contract, r.first_date, r.latest) for r in rows]


def test_each_version_with_latest_true_for_the_latest_last_date_of_its_pair(db):
    rows = run()
    assert [r.model_dump(exclude={"latest"}) for r in rows] == STORED
    assert [r.latest for r in rows] == LATEST
    assert db == ["read"]


def test_the_sql_reads_each_column_of_the_versions_in_order():
    assert cc._SQL.strip() == (
        "SELECT dataset, contract_market_code AS contract, market_and_exchange_names, contract_market_name, "
        "commodity_name,\n       contract_units, commodity_group_name, commodity_subgroup_name, first_date, last_date\n"
        "  FROM panels.cftc_contracts\n ORDER BY dataset, contract_market_code, first_date")


def test_dataset_keeps_only_its_contracts(db):
    assert picked(run(TFF)) == [(TFF, "13874A", r["first_date"], f) for r, f in zip(STORED[8:], LATEST[8:],
                                                                                        strict=True)]
    assert [r.contract for r in run(LEGACY)] == ["063731", "067651", "067651", "067651", "133742", "133742"]


def test_a_dataset_that_the_table_does_not_have_raises(db):
    with pytest.raises(ValueError, match=f"^'cot_cit_futures' is not a stored CFTC dataset: use one of {DISAGG}, "
                                         f"{LEGACY}, {TFF}$"):
        run("cot_cit_futures")


def test_search_finds_an_old_name_in_any_case_and_spacing_and_keeps_its_latest_flag(db):
    assert picked(run(search="  light   SWEET ")) == [(LEGACY, "067651", date(2000, 2, 8), False)]


@pytest.mark.parametrize(("search", "found"), [
    ("13874a", [STORED[8], STORED[9], STORED[10]]),  # the contract code
    ("chicago board of trade", STORED[:2]),  # market_and_exchange_names only
    ("wti-physical", STORED[3:6]),  # contract_market_name, also in old versions
    ("other crypto", [STORED[7]]),  # commodity_name only
    ("barrels", []),  # contract_units is not searched
])
def test_search_looks_in_the_code_and_the_3_names(db, search, found):
    assert [r.model_dump(exclude={"latest"}) for r in run(search=search)] == found


def test_the_latest_flag_comes_from_all_versions_of_the_pair_before_the_search(db):
    # The search finds only the old 133742 version: the latest version of the pair is another row.
    assert picked(run(search="other crypto")) == [(LEGACY, "133742", date(2025, 8, 12), False)]


def test_dataset_and_search_together(db):
    assert [r.contract for r in run(DISAGG, "wheat")] == ["001602", "001602"]
    assert run(LEGACY, "wheat") == []


@pytest.mark.parametrize("bad", ["", "   ", 5])
def test_a_search_with_no_text_raises_before_any_read(db, bad):
    with pytest.raises(ValueError, match="is not a search text: give a part of a name or code, for example 'wheat'$"):
        run(search=bad)
    assert db == []


def test_the_notebook_is_saved_from_one_run_from_the_top():
    cells = [c for c in json.loads(NOTEBOOK.read_text())["cells"] if c["cell_type"] == "code"]
    assert [c["execution_count"] for c in cells] == list(range(1, len(cells) + 1)), "not one run from the top: re-run"
    assert not any(o.get("output_type") == "error" for c in cells for o in c["outputs"])
