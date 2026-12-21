"""Read-only checks of etf_list() against prod. Skipped when there is no .env. The asserts print no FMP values."""
import pytest

from arora_data import _db, etf_list, sync
from arora_data.dates import EASTERN

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def test_one_symbol_is_the_row_of_the_table():
    (got,) = sync._sync(etf_list.etf_list)(" spy ")
    row = query("SELECT symbol, name, ingested_at FROM reference.etfs WHERE symbol = 'SPY'")[0]
    assert (got.symbol, got.name) == (row["symbol"], row["name"])
    assert got.as_of == row["ingested_at"].astimezone(EASTERN).date()


def test_all_symbols_gives_every_row_once():
    got = sync._sync(etf_list.etf_list)()
    assert len(got) == query("SELECT count(*) AS n FROM reference.etfs")[0]["n"]
    assert len({s.symbol for s in got}) == len(got)  # the order is the database collation, not Python's


def test_one_symbol_reads_the_symbol_index():
    plan = "\n".join(r[0] for r in query("EXPLAIN " + etf_list._SYMBOL_SQL.replace("$1", "'SPY'")))
    assert "Index Scan" in plan and "Seq Scan" not in plan, plan
