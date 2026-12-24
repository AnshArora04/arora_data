"""Read-only checks of usa_mergers_acquisitions() against prod. Skipped when there is no login. The asserts print no FMP values."""
import datetime as dt

import pytest

from arora_data import _db, mergers, sync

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


def test_a_ticker_gives_its_filings_as_the_acquirer_and_as_the_target():
    got = sync._sync(mergers.usa_mergers_acquisitions)("msft")
    rows = query("SELECT count(*) AS n FROM reference.mergers_acquisitions WHERE symbol = 'MSFT' OR targeted_symbol = 'MSFT'")
    assert len(got) == rows[0]["n"] > 0
    assert all("MSFT" in (r.symbol, r.targeted_symbol) for r in got)


def test_all_filings_in_a_range():
    got = sync._sync(mergers.usa_mergers_acquisitions)(start=dt.date(2025, 1, 1), end=dt.date(2025, 12, 31))
    rows = query("SELECT count(*) AS n FROM reference.mergers_acquisitions"
                 " WHERE transaction_date BETWEEN '2025-01-01' AND '2025-12-31'")
    assert len(got) == rows[0]["n"] > 0
    assert [r.transaction_date for r in got] == sorted(r.transaction_date for r in got)


def test_a_ticker_reads_the_two_symbol_indexes():
    text = plan(mergers._TICKER_SQL, "'0001-01-01'", "'9999-12-31'", "'MSFT'")
    assert "Index" in text and "Seq Scan" not in text, text
