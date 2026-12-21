"""Read-only checks of price_targets.py against prod: the index of each read and the rows of the table. Skipped when
there is no .env."""
import json

import pytest

from arora_data import _db, price_targets, sync

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)



@pytest.mark.parametrize(("fn", "sql", "table", "model"), [
    (price_targets.price_target_consensus, price_targets._CONSENSUS_SQL, "price_target_consensus",
     price_targets.PriceTargetConsensus),
    (price_targets.price_target_summary, price_targets._SUMMARY_SQL, "price_target_summary",
     price_targets.PriceTargetSummary)])
def test_price_targets_read_the_index_and_give_the_rows_of_the_table(fn, sql, table, model):
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}", "AAPL"))
    assert f"{table}_" in plan and "Seq Scan" not in plan, plan  # the unique index (ticker, date)
    rows = query(f"SELECT * FROM estimates.{table} WHERE ticker = 'AAPL' ORDER BY date")  # noqa: S608 - a constant table
    served = sync._sync(fn)(" aapl ")
    expected = [{k: r[k] for k in model.model_fields} for r in rows]
    for row in expected:
        if "publishers" in row:
            row["publishers"] = json.loads(row["publishers"])
    assert [r.model_dump() for r in served] == expected
    assert len(served) >= 150 and {r["source"] for r in rows} == {"fmp"}
    columns = query("SELECT column_name::text AS c FROM information_schema.columns"
                    " WHERE table_schema = 'estimates' AND table_name = $1", table)
    assert {r["c"] for r in columns} - set(model.model_fields) <= {"id", "source", "ingested_at"}
