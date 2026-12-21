"""Read-only checks of segments.py against prod: the index of each read and the rows of the table. Skipped when there is no
.env."""
import pytest

from arora_data import _db, segments, sync

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


# segments: revenue_segments is read through its unique index (ticker, fiscal_year, segment_type, segment_name).
@pytest.mark.parametrize("segment_type", [None, "product"])
def test_revenue_segments_read_the_index_and_give_the_rows_of_the_table(segment_type):
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {segments._SQL}", "AAPL", segment_type))
    assert "revenue_segments_ticker_fiscal_year_segment_type_segment_na_key" in plan and "Seq Scan" not in plan, plan
    rows = query("SELECT * FROM fundamentals.revenue_segments WHERE ticker = 'AAPL' AND ($1::text IS NULL OR"
                 " segment_type = $1) ORDER BY fiscal_year, segment_type, segment_name", segment_type)
    served = sync._sync(segments.revenue_segments)(" aapl ", segment_type)
    assert [r.model_dump() for r in served] == [{k: r[k] for k in segments.RevenueSegment.model_fields} for r in rows]
    assert len(served) >= 50 and {r["source"] for r in rows} == {"fmp"}
    columns = query("SELECT column_name::text AS c FROM information_schema.columns"
                    " WHERE table_schema = 'fundamentals' AND table_name = 'revenue_segments'")
    assert {r["c"] for r in columns} - set(segments.RevenueSegment.model_fields) == {"id", "source", "ingested_at"}
