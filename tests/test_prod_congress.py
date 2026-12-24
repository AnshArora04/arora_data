"""Read-only checks of usa_congress_trades() against prod. Skipped when there is no login. The asserts print no FMP
values."""
import datetime as dt

import pytest

from arora_data import _db, congress, sync

pytestmark = pytest.mark.skipif(not _db._found_dsn(), reason="no login")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


@pytest.mark.parametrize(("chamber", "table"), [("senate", "gov.senate_trading"), ("house", "gov.house_trading")])
def test_a_ticker_gives_its_rows_in_all_3_forms(chamber, table):
    got = sync._sync(congress.usa_congress_trades)(chamber, "brk.b")
    n = query(f"SELECT count(*) AS n FROM {table} WHERE symbol IN ('BRK-B', 'BRK.B', 'BRK/B')")[0]["n"]  # noqa: S608
    assert n and len(got) == n
    assert [t.transaction_date for t in got] == sorted(t.transaction_date for t in got)


@pytest.mark.parametrize(("chamber", "table"), [("senate", "gov.senate_trading"), ("house", "gov.house_trading")])
def test_a_range_gives_every_row_in_it(chamber, table):
    start, end = dt.date(2026, 1, 1), dt.date(2026, 6, 30)
    got = sync._sync(congress.usa_congress_trades)(chamber, None, start, end)
    n = query(f"SELECT count(*) AS n FROM {table} WHERE transaction_date BETWEEN $1 AND $2", start, end)[0]["n"]  # noqa: S608
    assert n and len(got) == n
    assert {t.member_id for t in got} - {None}, "the member id column is empty"


@pytest.mark.parametrize("chamber", ["senate", "house"])
def test_a_ticker_read_uses_the_symbol_index(chamber):
    sql = congress._TICKER_SQL[chamber].replace("$1", "ARRAY['NVDA']").replace("$2", "'2026-01-01'::date")
    plan = "\n".join(r[0] for r in query("EXPLAIN " + sql.replace("$3", "'2026-12-19'::date")))
    assert "Index" in plan and "Seq Scan" not in plan, plan
