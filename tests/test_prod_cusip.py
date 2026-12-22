"""Read-only checks of cusip_tickers() against prod. Skipped when there is no .env. The asserts print no OpenFIGI
values."""
import pytest

from arora_data import _db, cusip, sync

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def test_a_ticker_gives_its_rows_of_both_maps_the_sec_rows_first():
    got = sync._sync(cusip.cusip_tickers)(ticker="brk.b")
    sec = query("SELECT count(*) AS n FROM reference.sec_cusip_ticker_map WHERE ticker = 'BRK-B'")[0]["n"]
    figi = query("SELECT count(*) AS n FROM reference.cusip_ticker_map WHERE resolved AND ticker IN ('BRK-B', 'BRK/B', 'BRK.B')")[0]["n"]
    assert sec and figi
    assert [r.source for r in got] == ["sec"] * sec + ["openfigi"] * figi


def test_a_cusip_gives_its_rows_and_leaves_out_the_unresolved_ones():
    code = query("SELECT cusip FROM reference.sec_cusip_ticker_map WHERE ticker = 'AAPL'")[0]["cusip"]
    assert {r.source for r in sync._sync(cusip.cusip_tickers)(code.lower())} == {"sec", "openfigi"}
    miss = query("SELECT cusip FROM reference.cusip_ticker_map WHERE NOT resolved LIMIT 1")[0]["cusip"]
    assert [r.source for r in sync._sync(cusip.cusip_tickers)(miss)] in ([], ["sec"])


@pytest.mark.parametrize(("code", "forms"), [("NULL", "ARRAY['BRK-B', 'BRK/B', 'BRK.B']"), ("'037833100'", "ARRAY[]::text[]")])
def test_the_read_uses_the_indexes(code, forms):
    plan = "\n".join(r[0] for r in query("EXPLAIN " + cusip._SQL.replace("$1", code).replace("$2", forms)))
    assert "Index" in plan and "Seq Scan" not in plan, plan
