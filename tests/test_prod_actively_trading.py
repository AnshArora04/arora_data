"""Read-only checks of actively_trading() against prod. Skipped when there is no login. The asserts print no FMP
values."""
import datetime as dt

import pytest

from arora_data import _db, actively_trading, sync
from arora_data.dates import today_et

pytestmark = pytest.mark.skipif(not _db._found_dsn(), reason="no login")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def test_today_is_the_active_symbols_of_the_newest_read():
    got = sync._sync(actively_trading.actively_trading)(today_et())
    row = query("""SELECT count(*) FILTER (WHERE is_actively_trading) AS n, max(ingested_at)::date AS newest
                     FROM reference.actively_trading_status""")[0]
    assert len(got) == len({s.symbol for s in got}) == row["n"]
    assert {s.read_date for s in got} == {row["newest"]} and not any(s.inactive_since for s in got)


@pytest.mark.parametrize("as_of", [actively_trading.FIRST_DATE, dt.date(2026, 8, 20)])
def test_a_past_date_is_the_rule_of_the_table(as_of):
    got = sync._sync(actively_trading.actively_trading)(as_of)
    row = query("""SELECT count(*) AS n FROM reference.actively_trading_status
                    WHERE first_seen_at::date <= $1 AND (is_actively_trading OR ingested_at::date > $1)""", as_of)[0]
    assert len(got) == row["n"] > 60_000  # a read with only the US has about 26,000
    assert {s.read_date for s in got} == {as_of - dt.timedelta(days=(as_of.weekday() - 5) % 7)}  # the Saturday


def test_one_symbol():
    (got,) = sync._sync(actively_trading.actively_trading)(today_et(), " brk.b ")
    assert got.symbol == "BRK-B" and got.name
