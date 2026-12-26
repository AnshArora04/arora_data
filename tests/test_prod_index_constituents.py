"""Read-only checks of index_constituents() against prod. Skipped when there is no login. The asserts print no FMP values."""
import datetime as dt

import pytest

from arora_data import _db, index_constituents, sync
from arora_data.dates import today_et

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


def test_the_names_are_the_stored_names():
    with pytest.raises(ValueError, match=r"use one of dowjones, nasdaq, sp500$"):
        sync._sync(index_constituents.index_constituents)("ndx", today_et())


def test_members_today_are_the_rows_with_no_removal():
    today = today_et()
    for name in ("sp500", "nasdaq", "dowjones"):
        got = sync._sync(index_constituents.index_constituents)(name, today)
        current = query("SELECT ticker FROM reference.index_constituents WHERE index_name = $1 AND removal_date IS NULL"
                        " AND effective_date <= $2", name, today)
        assert sorted(r.ticker for r in got) == sorted(r["ticker"] for r in current)


def test_members_on_a_past_date_follow_the_membership_rule():
    on = dt.date(2020, 1, 2)
    got = sync._sync(index_constituents.index_constituents)("sp500", on)
    assert 490 <= len(got) <= 510  # 502 on 2026-12-19
    assert all(r.effective_date <= on and (r.removal_date is None or r.removal_date > on) for r in got)


def test_the_table_is_small_enough_for_a_scan():
    # The planner scans the small table; the members read needs no index while it stays small.
    rows = query("SELECT reltuples::bigint AS n FROM pg_class WHERE oid = 'reference.index_constituents'::regclass")
    assert rows[0]["n"] < 50_000
