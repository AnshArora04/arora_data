"""Read-only checks of ratings.py against prod: the index of the read and the rows of the table. Skipped when there is
no .env."""
import pytest

from arora_data import _db, ratings, sync

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)



# financial_ratings (836k rows) is read only through its primary key (ticker, date); the direct SQL does the same.
def test_financial_ratings_read_the_index_and_give_the_rows_of_the_table():
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {ratings._SQL}", "AAPL"))
    assert "financial_ratings_" in plan and "Seq Scan" not in plan, plan
    rows = query("SELECT * FROM estimates.financial_ratings WHERE ticker = 'AAPL' ORDER BY date")
    served = sync._sync(ratings.financial_ratings)(" aapl ")
    fields = ratings.FinancialRating.model_fields
    assert [r.model_dump() for r in served] == [{k: r[k] for k in fields} for r in rows]
    assert len(served) >= 200 and {r["source"] for r in rows} == {"fmp"}
    columns = query("SELECT column_name::text AS c FROM information_schema.columns"
                    " WHERE table_schema = 'estimates' AND table_name = 'financial_ratings'")
    assert {r["c"] for r in columns} - set(fields) == {"source", "ingested_at"}
