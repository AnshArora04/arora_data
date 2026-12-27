"""Read-only checks of stock_list() against prod. Skipped when there is no login. The asserts print no FMP values."""
import time

import pytest

from arora_data import _db, stock_list, sync

pytestmark = pytest.mark.skipif(not _db._found_dsn(), reason="no login")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


@pytest.fixture(scope="module")
def stocks():
    return sync._sync(stock_list.stock_list)()


def test_each_stock_with_prices_comes_once_and_no_etf(stocks):
    got = {s.ticker for s in stocks}
    assert len(got) == len(stocks)
    foreign = {r["ticker"] for r in query("SELECT ticker FROM reference.international_listings")}
    priced = {r["ticker"] for r in query(
        "SELECT DISTINCT ticker FROM market.daily_prices WHERE region = 'us' AND date >= '2026-01-01'")}
    # Not reference.etfs: it keeps closed ETFs, and a company can have such a ticker now.
    etfs = {r["ticker"] for r in query("SELECT ticker FROM reference.company_profiles WHERE is_etf")}
    assert len(foreign) > 12_000 and foreign <= got and len(priced & etfs) > 400
    assert len((got - foreign) ^ (priced - etfs)) == 0  # len: a failure prints no ticker


@pytest.fixture(scope="module")
def without_new_prices():
    return [r["ticker"] for r in query("""SELECT ticker FROM reference.tickers t WHERE (SELECT true FROM market.daily_prices d
        WHERE d.region = 'us' AND d.ticker = t.ticker AND d.date >= '2026-01-01' LIMIT 1) IS NULL""")]


@pytest.mark.parametrize("first", range(1990, 2026, 6))
def test_no_us_ticker_has_only_prices_before_2026(without_new_prices, first):
    # The SQL of stock_list() looks only at the prices from 2026-01-01.
    assert query("""SELECT count(*) AS n FROM market.daily_prices WHERE region = 'us' AND ticker = ANY($1)
        AND date >= make_date($2::int, 1, 1) AND date < make_date($2::int + 6, 1, 1)""", without_new_prices, first)[0]["n"] == 0


def test_the_fields_are_there_and_one_stock_comes_in_both_forms(stocks):
    assert all(s.name and s.country and s.exchange and s.currency and s.trades_now is not None for s in stocks)
    for forms in (("brk.b", "BRK-B"), ("SAP.DE", "sap-de")):
        (one,), (two,) = (sync._sync(stock_list.stock_list)(f) for f in forms)
        assert one == two and one in stocks


def test_the_list_comes_in_time(stocks):
    start = time.monotonic()
    sync._sync(stock_list.stock_list)()
    assert time.monotonic() - start < 4  # with the connection; the goal for the query is 2 s
