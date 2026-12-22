"""Read-only checks of cftc_contracts() against prod. Skipped when there is no .env. panels.cftc_contracts is small
(6,342 rows on 2026-12-20), thus a full read is permitted. panels.snapshots is big: only cftc_cot._stored() reads it,
with its skip scan of the primary key."""
import pytest

from arora_data import _db, cftc_contracts, cftc_cot, sync

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")

_COLUMNS = ("dataset, contract_market_code AS contract, market_and_exchange_names, contract_market_name,"
            " commodity_name, contract_units, commodity_group_name, commodity_subgroup_name, first_date, last_date")
# The latest flag from SQL, not from the Python of the module: the latest last_date of each dataset and code.
_LATEST = "last_date = max(last_date) OVER (PARTITION BY dataset, contract_market_code) AS latest"
# The combined and TFF datasets: panels.snapshots holds their reports only from 2026-06-16.
_LATE_DATASETS = {"cot_legacy_combined", "cot_disaggregated_combined", "cot_tff_futures", "cot_tff_combined"}


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def served(dataset=None, search=None):
    return [r.model_dump() for r in sync._sync(cftc_contracts.cftc_contracts)(dataset, search)]


def test_each_version_is_the_table_with_one_latest_row_for_each_pair():
    rows = query(f"SELECT {_COLUMNS}, {_LATEST} FROM panels.cftc_contracts"  # noqa: S608 (constants of this test)
                 " ORDER BY dataset, contract_market_code, first_date")
    got = served()
    assert len(got) > 6000 and got == [dict(r) for r in rows]
    pairs = {(r["dataset"], r["contract"]) for r in got}
    assert sum(r["latest"] for r in got) == len(pairs), "a pair has no latest row, or 2"
    assert any(r["contract_units"] is None for r in got) and any(r["commodity_group_name"] is None for r in got)


def test_dataset_and_search_are_the_rows_that_sql_finds():
    rows = query(f"SELECT {_COLUMNS}, {_LATEST} FROM panels.cftc_contracts"  # noqa: S608 (constants of this test)
                 " ORDER BY dataset, contract_market_code, first_date")
    wanted = [dict(r) for r in rows if r["dataset"] == "cot_legacy_futures"]
    found = query("SELECT dataset, contract_market_code, first_date FROM panels.cftc_contracts"
                  " WHERE dataset = 'cot_legacy_futures' AND (contract_market_code ILIKE '%crude oil%'"
                  " OR market_and_exchange_names ILIKE '%crude oil%' OR contract_market_name ILIKE '%crude oil%'"
                  " OR commodity_name ILIKE '%crude oil%')")
    keys = {(r["dataset"], r["contract_market_code"], r["first_date"]) for r in found}
    got = served("cot_legacy_futures", "  CRUDE   oil ")
    assert len(got) > 10 and got == [r for r in wanted if (r["dataset"], r["contract"], r["first_date"]) in keys]
    assert any(not r["latest"] for r in got), "an old version must be found too"


def test_each_contract_of_cftc_cot_is_here_and_the_others_are_combined_or_tff_contracts():
    stored = {(r["dataset"], r["contract"]): r["latest_date"] for r in sync._sync(cftc_cot._stored)()}
    got = served()
    latest = {(r["dataset"], r["contract"]): r["last_date"] for r in got if r["latest"]}
    assert stored and {k: latest.get(k) for k in stored} == stored, "a cftc_cot() contract has no rows, or other dates"
    assert {d for d, _ in set(latest) - set(stored)} <= _LATE_DATASETS
    assert {r["dataset"] for r in got} == {d for d, _ in stored}
    with pytest.raises(ValueError, match="^'cot_cit_futures' is not a stored CFTC dataset: use one of "
                                         "cot_disaggregated_combined, cot_disaggregated_futures, "):
        served("cot_cit_futures")
