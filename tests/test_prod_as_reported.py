"""Read-only checks of as_reported.py against prod: the index of each read and the rows of the table. Skipped when there is no
login."""
import json
from decimal import Decimal

import pytest

from arora_data import _db, as_reported, sync

pytestmark = pytest.mark.skipif(not _db._found_dsn(), reason="no login")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


# as_reported: each of the 8 tables is read through its primary key (ticker, fiscal_year[, fiscal_quarter]).
@pytest.mark.parametrize(("statement", "period"), sorted(as_reported._SQL))
def test_statements_as_reported_read_the_primary_key_and_every_column_but_the_load_columns(statement, period):
    sql = as_reported._SQL[statement, period]
    table = sql.split(" FROM fundamentals.")[1].split()[0]
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}", "AAPL"))
    assert f"{table}_pkey" in plan and "Seq Scan" not in plan, plan
    columns = {r["c"] for r in query("SELECT column_name::text AS c FROM information_schema.columns"
                                     " WHERE table_schema = 'fundamentals' AND table_name = $1", table)}
    assert columns - set(as_reported.ReportedStatement.model_fields) == {"source", "ingested_at"}
    assert ("fiscal_quarter" in columns) == (period == "quarterly")


def test_statements_as_reported_give_the_rows_of_the_table_with_data_as_decimals():
    rows = query("SELECT * FROM fundamentals.financial_statements_full_as_reported_quarterly WHERE ticker = 'AAPL'"
                 " ORDER BY fiscal_year, fiscal_quarter")
    served = sync._sync(as_reported.usa_statements_as_reported)(" aapl ", "full", "quarterly")
    assert [r.model_dump() for r in served] == [
        {**{k: r[k] for k in as_reported.ReportedStatement.model_fields}, "data": json.loads(r["data"], parse_float=Decimal)}
        for r in rows]
    assert len(served) >= 40 and {r["source"] for r in rows} == {"fmp"}
    values = [v for r in served for v in r.data.values()]
    assert not any(isinstance(v, float) for v in values) and any(isinstance(v, Decimal) for v in values)
