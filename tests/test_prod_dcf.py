"""Read-only checks of dcf_valuations() against prod. Skipped when there is no .env. The asserts print no FMP values."""
import datetime as dt

import pytest

from arora_data import _db, dcf, sync

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def test_dcf_valuations_is_the_rows_of_the_table():
    start, end = dt.date(2026, 6, 1), dt.date(2026, 12, 19)
    got = sync._sync(dcf.dcf_valuations)("aapl", start, end)
    rows = query("SELECT date, dcf, stock_price FROM reference.dcf_valuations"
                 " WHERE ticker = 'AAPL' AND date BETWEEN $1 AND $2 ORDER BY date", start, end)
    assert got and [(r.date, r.dcf, r.stock_price) for r in got] == [tuple(r) for r in rows]


def test_unknown_ticker_raises():
    with pytest.raises(ValueError, match="is not a ticker"):
        sync._sync(dcf.dcf_valuations)("NOT-A-TICKER")


def test_reported_currency_is_still_empty():
    # The docstring says the column has no value; a value would need the column in the row.
    assert query("SELECT count(reported_currency) AS n FROM reference.dcf_valuations")[0]["n"] == 0


@pytest.mark.parametrize("sql", [dcf._DCF_SQL.replace("$2", "'2026-01-01'").replace("$3", "'2026-12-31'"),
                                 dcf._KNOWN_SQL])
def test_reads_use_the_ticker_index(sql):
    plan = "\n".join(r[0] for r in query("EXPLAIN " + sql.replace("$1", "'AAPL'")))
    assert "Index" in plan and "Seq Scan" not in plan, plan
