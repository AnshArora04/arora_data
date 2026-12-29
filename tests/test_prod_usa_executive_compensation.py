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


def test_all_years_are_stored_rows_newest_first_and_each_row_of_the_newest_filing_has_its_person():
    got = sync._sync(usa_executive_compensation.usa_executive_compensation)("aapl")
    rows = query(usa_executive_compensation._TICKER_SQL, "AAPL")
    key = [(r["year"], r["name_and_position"]) for r in rows]
    place = [key.index((r.year, r.name_and_position)) for r in got]
    assert got and place == sorted(set(place))  # rows of the table, in its order, each one time
    assert all(r.model_dump() == dict(rows[i]) for i, r in zip(place, got, strict=True))
    person = usa_executive_compensation._person
    assert {(r["year"], n[0][0], n[0][-1]) for r in rows if (n := person(r["name_and_position"]))} == {
        (r.year, n[0][0], n[0][-1]) for r in got if (n := person(r.name_and_position))}  # no person and year is lost


def test_one_year_is_the_year_of_all_years():
    get = sync._sync(usa_executive_compensation.usa_executive_compensation)
    assert get("AAPL", 2025) == [r for r in get("AAPL") if r.year == 2025] != []


@pytest.mark.parametrize(("sql", "literals"), [(usa_executive_compensation._TICKER_SQL, ("'AAPL'",)),
                                               (usa_executive_compensation._YEAR_SQL, ("'AAPL'", "2025"))])
def test_reads_use_the_ticker_index(sql, literals):
    # The table holds about 739,000 rows: a read that scans it is too slow.
    text = plan(sql, *literals)
    assert "Index" in text and "Seq Scan" not in text, text
