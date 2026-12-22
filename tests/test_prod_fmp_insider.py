"""Read-only checks of fmp_insider_trades() against prod. Skipped when there is no .env. The asserts print no FMP
values. Each query reads gov.insider_trades (about 1.2 million rows) only through its (symbol, transaction_date)
index."""
import datetime as dt

import pytest

from arora_data import _db, fmp_insider as fi, sync

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def test_a_ticker_gives_every_row_in_the_range():
    start, end = dt.date(2025, 1, 1), dt.date(2026, 12, 19)
    got = sync._sync(fi.fmp_insider_trades)("aapl", start, end)
    n = query("SELECT count(*) AS n FROM gov.insider_trades WHERE symbol = 'AAPL' AND transaction_date BETWEEN $1 AND $2",
              start, end)[0]["n"]
    assert n and len(got) == n
    assert [r.transaction_date for r in got] == sorted(r.transaction_date for r in got)
    assert {r.symbol for r in got} == {"AAPL"}


def test_the_read_uses_the_symbol_index():
    sql = fi._SQL.replace("$1", "'AAPL'").replace("$2", "'2020-01-01'::date").replace("$3", "'2026-12-19'::date")
    plan = "\n".join(r[0] for r in query("EXPLAIN " + sql))
    assert "Index Scan" in plan and "Seq Scan" not in plan, plan
