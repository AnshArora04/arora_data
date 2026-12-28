"""Read-only checks of usa_company_notes() against prod. Skipped when there is no login. The asserts print no FMP values."""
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


def test_company_notes_are_the_rows_of_the_newest_read():
    rows = query("SELECT ticker, title, note_symbol, exchange, ingested_at::date AS day FROM reference.company_notes")
    newest = {r["ticker"]: r["day"] for r in sorted(rows, key=lambda r: r["day"])}
    dropped = {r["ticker"] for r in rows if r["day"] < newest[r["ticker"]]}
    assert len(dropped) > 20  # the rule has work to do
    for ticker in ("AAPL", *sorted(dropped)[:3]):
        got = [(r.title, r.note_symbol, r.exchange, r.as_of) for r in sync._sync(usa_company_notes.usa_company_notes)(ticker)]
        want = {(r["title"], r["note_symbol"], r["exchange"], r["day"]) for r in rows
                if r["ticker"] == ticker and r["day"] == newest[ticker]}
        assert len(got) == len(want) > 0 and len(set(got) ^ want) == 0  # len: a failure prints no title


def test_company_notes_reads_the_ticker_index():
    text = plan(usa_company_notes._NOTES_SQL, "'AAPL'")
    assert "Index" in text and "Seq Scan" not in text, text
