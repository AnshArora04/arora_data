"""Read-only checks of grades.py against prod: the index of each read and the rows of the table. Skipped when there is
no login."""
from datetime import date

import pytest

from arora_data import _db, grades, sync

pytestmark = pytest.mark.skipif(not _db._found_dsn(), reason="no login")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


# analyst_grades (593k rows) is read only through its index; the direct SQL of each test does the same.
GRADES = [(grades.analyst_grades, grades._GRADES_SQL, "analyst_grades", grades.AnalystGrade, "date, grading_company",
           {"id", "source", "ingested_at"}),
          (grades.grades_consensus, grades._CONSENSUS_SQL, "grades_consensus", grades.GradesConsensus, "date",
           {"source", "ingested_at"}),
          (grades.grades_historical, grades._HISTORICAL_SQL, "grades_historical", grades.GradeCounts, "date",
           {"source", "ingested_at"})]


@pytest.mark.parametrize(("fn", "sql", "table", "model", "order", "left_out"), GRADES)
def test_grades_read_the_index_and_give_the_rows_of_the_table(fn, sql, table, model, order, left_out):
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}", ["AAPL", "MSFT"], date.min, date.max))
    assert f"{table}_" in plan and "Seq Scan" not in plan, plan  # the primary key or another index of the table
    rows = query(f"SELECT * FROM estimates.{table} WHERE ticker = 'AAPL' ORDER BY {order}")  # noqa: S608 - constants only
    served = sync._sync(fn)(" aapl ")
    assert [r.model_dump() for r in served] == [{k: r[k] for k in model.model_fields} for r in rows]
    assert len(served) >= 90 and {r["source"] for r in rows} == {"fmp"}
    # A list and 2 limits give the same rows as one call for each ticker, cut to the dates.
    start, end = rows[-60]["date"], rows[-30]["date"]
    both = sync._sync(fn)(["MSFT", "AAPL"], start, end)
    assert both == [r for t in ("AAPL", "MSFT") for r in sync._sync(fn)(t) if start <= r.date <= end] and both
    with pytest.raises(ValueError, match=f"^estimates.{table} has no ticker 'NOT-A-TICKER'$"):
        sync._sync(fn)("NOT-A-TICKER")
    columns = query("SELECT column_name::text AS c FROM information_schema.columns"
                    " WHERE table_schema = 'estimates' AND table_name = $1", table)
    assert {r["c"] for r in columns} - set(model.model_fields) == left_out
