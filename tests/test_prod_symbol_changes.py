"""Read-only checks of symbol_changes() against prod. Skipped when there is no .env. The asserts print no FMP
values."""
import pytest

from arora_data import _db, symbol_changes, sync

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def test_a_ticker_gives_its_changes_as_the_old_or_the_new_symbol():
    got = sync._sync(symbol_changes.symbol_changes)(" meta ")
    n = query("SELECT count(*) AS n FROM reference.symbol_changes WHERE old_symbol = 'META' OR new_symbol = 'META'")[0]["n"]
    assert len(got) == n > 0
    assert all("META" in (r.old_symbol, r.new_symbol) for r in got)


def test_all_changes_match_the_table_oldest_first():
    got = sync._sync(symbol_changes.symbol_changes)()
    assert len(got) == query("SELECT count(*) AS n FROM reference.symbol_changes")[0]["n"]
    assert [r.change_date for r in got] == sorted(r.change_date for r in got)


def test_a_ticker_reads_both_symbol_indexes():
    # Bound values, as the function sends them: the NULL filter must drop out of the plan.
    plan = "\n".join(r[0] for r in query("EXPLAIN " + symbol_changes._CHANGES_SQL, "META"))
    assert "idx_symbol_changes_old_symbol" in plan and "idx_symbol_changes_new_symbol" in plan, plan
    assert "Seq Scan" not in plan, plan
