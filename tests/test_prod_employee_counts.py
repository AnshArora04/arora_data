"""Read-only checks of employee_counts() against prod. Skipped when there is no .env. The asserts print no FMP
values."""
import pytest

from arora_data import _db, employee_counts, sync

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def test_employee_counts_is_the_rows_of_the_table():
    got = sync._sync(employee_counts.employee_counts)("aapl")
    rows = query("SELECT period_of_report, employee_count, form_type FROM reference.employee_count_history"
                 " WHERE ticker = 'AAPL' ORDER BY period_of_report")
    assert got and [(r.period_of_report, r.employee_count, r.form_type) for r in got] == [tuple(r) for r in rows]


def test_unknown_ticker_raises():
    with pytest.raises(ValueError, match="is not a ticker"):
        sync._sync(employee_counts.employee_counts)("NOT-A-TICKER")


def test_read_uses_the_ticker_index():
    plan = "\n".join(r[0] for r in query("EXPLAIN " + employee_counts._COUNTS_SQL.replace("$1", "'AAPL'")))
    assert "Index" in plan and "Seq Scan" not in plan, plan
