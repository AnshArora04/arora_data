"""Read-only checks of delisted_companies() against prod. Skipped when there is no .env. The asserts print no FMP
values."""
import datetime as dt

import pytest

from arora_data import _db, delisted, sync

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def test_a_symbol_with_2_delistings_gives_both_oldest_first():
    # A symbol with 2 rows, found by a query (no stored symbol is named in this public file).
    (pick,) = query("SELECT symbol FROM reference.delisted_companies GROUP BY symbol HAVING count(*) = 2 ORDER BY symbol"
                    " LIMIT 1")
    got = sync._sync(delisted.delisted_companies)(f" {pick['symbol'].lower()} ")
    rows = query("SELECT delisted_date FROM reference.delisted_companies WHERE symbol = $1 ORDER BY 1", pick["symbol"])
    assert [r.delisted_date for r in got] == [r["delisted_date"] for r in rows] and len(rows) == 2


def test_all_rows_and_a_date_range_match_the_table():
    every = sync._sync(delisted.delisted_companies)()
    assert len(every) == query("SELECT count(*) AS n FROM reference.delisted_companies")[0]["n"]
    start, end = dt.date(2025, 1, 1), dt.date(2025, 12, 31)
    got = sync._sync(delisted.delisted_companies)(start=start, end=end)
    assert len(got) == query("SELECT count(*) AS n FROM reference.delisted_companies WHERE delisted_date BETWEEN $1 AND $2",
                             start, end)[0]["n"]
    assert all(start <= r.delisted_date <= end for r in got)


def test_a_ticker_reads_the_symbol_index():
    # Bound values, as the function sends them: the NULL filters must drop out of the plan.
    plan = "\n".join(r[0] for r in query("EXPLAIN " + delisted._DELISTED_SQL, "AAPL", None, None))
    assert "Index" in plan and "Seq Scan" not in plan, plan
