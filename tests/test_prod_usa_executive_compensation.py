"""Read-only checks of usa_executive_compensation() against prod. Skipped when there is no login. The asserts print no FMP values."""

import pytest

from arora_data import _db, usa_executive_compensation, sync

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


def test_one_year_is_the_rows_of_the_table():
    got = sync._sync(usa_executive_compensation.usa_executive_compensation)("aapl", 2025)
    rows = query("SELECT name_and_position FROM reference.executive_compensation WHERE ticker = 'AAPL' AND year = 2025"
                 " ORDER BY name_and_position")
    assert [r.name_and_position for r in got] == [r["name_and_position"] for r in rows] and got


def test_all_years_newest_first():
    got = sync._sync(usa_executive_compensation.usa_executive_compensation)("AAPL")
    assert len(got) == query("SELECT count(*) AS n FROM reference.executive_compensation WHERE ticker = 'AAPL'")[0]["n"]
    assert [r.year for r in got] == sorted((r.year for r in got), reverse=True)


@pytest.mark.parametrize(("sql", "literals"), [(usa_executive_compensation._TICKER_SQL, ("'AAPL'",)),
                                               (usa_executive_compensation._YEAR_SQL, ("'AAPL'", "2025"))])
def test_reads_use_the_ticker_index(sql, literals):
    # The table holds about 739,000 rows: a read that scans it is too slow.
    text = plan(sql, *literals)
    assert "Index" in text and "Seq Scan" not in text, text
