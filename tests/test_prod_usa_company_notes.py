"""Read-only checks of usa_company_notes() against prod. Skipped when there is no login. The asserts print no FMP values."""
import datetime as dt

import pytest

from arora_data import _db, usa_company_notes, sync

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


def test_company_notes_are_the_rows_of_the_table():
    got = sync._sync(usa_company_notes.usa_company_notes)("aapl")
    rows = query("SELECT title, note_symbol, exchange FROM reference.company_notes WHERE ticker = 'AAPL'"
                 " ORDER BY title, note_symbol")
    assert [(r.title, r.note_symbol, r.exchange) for r in got] == [tuple(r) for r in rows] and got
    assert all(isinstance(r.as_of, dt.date) for r in got)


def test_company_notes_reads_the_ticker_index():
    text = plan(usa_company_notes._NOTES_SQL, "'AAPL'")
    assert "Index" in text and "Seq Scan" not in text, text
