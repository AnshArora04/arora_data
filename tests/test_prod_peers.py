"""Read-only checks of fmp_stock_peers() against prod. Skipped when there is no login. The asserts print no FMP values."""
import datetime as dt

import pytest

from arora_data import _db, peers, sync

pytestmark = pytest.mark.skipif(not _db._found_dsn(), reason="no login")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def plan(sql, *literals):
    """The query plan of sql with $1, $2, ... replaced by the literals, which are SQL text."""
    for n, literal in reversed(list(enumerate(literals, 1))):
        sql = sql.replace(f"${n}", literal)
    return "\n".join(r[0] for r in query("EXPLAIN " + sql))


def test_stock_peers_are_the_rows_of_the_table():
    got = sync._sync(peers.fmp_stock_peers)("aapl", all_reads=True)
    rows = query("SELECT peer_ticker, ingested_at::date AS as_of FROM reference.stock_peers WHERE ticker = 'AAPL'"
                 " ORDER BY peer_ticker")
    assert [p.peer_ticker for p in got] == [r["peer_ticker"] for r in rows] and got
    assert {p.ticker for p in got} == {"AAPL"} and all(isinstance(p.as_of, dt.date) for p in got)
    # The default: only the peers of the newest read (operator decision of 2026-12-20).
    newest = max(r["as_of"] for r in rows)
    assert [p.peer_ticker for p in sync._sync(peers.fmp_stock_peers)("aapl")] == [
        r["peer_ticker"] for r in rows if r["as_of"] == newest]


def test_stock_peers_reads_the_ticker_index():
    text = plan(peers._PEERS_SQL, "'AAPL'")
    assert "Index" in text and "Seq Scan" not in text, text
