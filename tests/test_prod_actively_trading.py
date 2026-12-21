"""Read-only checks of actively_trading() against prod. Skipped when there is no .env. The asserts print no FMP
values."""
import pytest

from arora_data import _db, actively_trading, sync
from arora_data.dates import EASTERN

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def test_one_symbol_is_the_row_of_the_table():
    (got,) = sync._sync(actively_trading.actively_trading)(" brk.b ")
    row = query("SELECT * FROM reference.actively_trading_status WHERE symbol = 'BRK-B'")[0]
    assert (got.symbol, got.name, got.is_actively_trading) == (row["symbol"], row["name"], row["is_actively_trading"])
    assert (got.first_seen, got.last_seen) == (row["first_seen_at"].astimezone(EASTERN).date(),
                                               row["last_seen_at"].astimezone(EASTERN).date())


def test_all_symbols_gives_every_row_once_and_inactive_since_only_for_inactive_rows():
    got = sync._sync(actively_trading.actively_trading)()
    assert len(got) == query("SELECT count(*) AS n FROM reference.actively_trading_status")[0]["n"]
    assert len({s.symbol for s in got}) == len(got)  # the order is the database collation, not Python's
    assert all((s.inactive_since is None) == s.is_actively_trading for s in got)
    assert all(s.inactive_since > s.last_seen for s in got if s.inactive_since)


def test_one_symbol_reads_the_symbol_index():
    plan = "\n".join(r[0] for r in query("EXPLAIN " + actively_trading._SYMBOL_SQL.replace("$1", "'AAPL'")))
    assert "Index Scan" in plan and "Seq Scan" not in plan, plan
