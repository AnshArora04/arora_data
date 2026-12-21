"""Read-only checks of share_float() against prod. Skipped when there is no .env. The asserts print no FMP values."""
import datetime as dt

import pytest

from arora_data import _db, share_float, sync

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def test_share_float_is_the_rows_of_the_table():
    start, end = dt.date(2026, 7, 1), dt.date(2026, 12, 18)
    got = sync._sync(share_float.share_float)("aapl", start, end)
    rows = query("SELECT date, free_float_pct, float_shares, outstanding_shares FROM reference.share_float"
                 " WHERE symbol = 'AAPL' AND date BETWEEN $1 AND $2 ORDER BY date", start, end)
    assert got and [(r.date, r.free_float_pct, r.float_shares, r.outstanding_shares) for r in got] == [tuple(r) for r in rows]


def test_unknown_ticker_raises():
    with pytest.raises(ValueError, match="is not a ticker"):
        sync._sync(share_float.share_float)("NOT-A-TICKER")


@pytest.mark.parametrize("sql", [share_float._FLOAT_SQL.replace("$2", "'2026-01-01'").replace("$3", "'2026-12-31'"),
                                 share_float._KNOWN_SQL])
def test_reads_use_the_symbol_index(sql):
    plan = "\n".join(r[0] for r in query("EXPLAIN " + sql.replace("$1", "'AAPL'")))
    assert "Index" in plan and "Seq Scan" not in plan, plan
