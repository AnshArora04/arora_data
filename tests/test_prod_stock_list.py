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


def test_only_a_stock_that_does_not_trade_has_an_end_and_a_new_ticker(stocks):
    stopped = [s for s in stocks if not s.trades_now]
    dated, renamed = [s for s in stocks if s.listing_ended], [s for s in stocks if s.new_ticker]
    assert len([s for s in dated + renamed if s.trades_now]) == 0
    assert len(dated) >= 30 and len(dated) > 0.8 * len(stopped) and len(renamed) >= 10


def test_the_end_and_the_new_ticker_come_from_the_newest_reads(stocks):
    # Without the LIMIT 1 of the SQL: every end day and every new ticker of each stopped stock, in Python.
    ends = query("""SELECT d.symbol, d.delisted_date AS day, d.ingested_at::date AS read, a.last_seen_at::date AS seen
        FROM reference.delisted_companies d JOIN reference.actively_trading_status a ON a.symbol = d.symbol
        WHERE NOT a.is_actively_trading""")
    changes = query("""SELECT c.old_symbol AS symbol, c.new_symbol, c.change_date AS day, c.id, a.last_seen_at::date AS seen
        FROM reference.symbol_changes c JOIN reference.actively_trading_status a ON a.symbol = c.old_symbol
        WHERE NOT a.is_actively_trading""")
    end = {r["symbol"]: r for r in sorted(ends, key=lambda r: (r["read"], r["day"]))}
    change = {r["symbol"]: r for r in sorted(changes, key=lambda r: (r["day"], r["id"]))}
    end, change = ({s: r for s, r in d.items() if (r["seen"] - r["day"]).days <= 90} for d in (end, change))
    stopped = {s.ticker.replace(".", "-"): s for s in stocks if not s.trades_now}
    assert len([k for k, s in stopped.items() if s.new_ticker != change.get(k, {}).get("new_symbol")]) == 0
    days = {k: [d[k]["day"] for d in (end, change) if k in d] for k in stopped}
    assert len([k for k, s in stopped.items() if s.listing_ended != min(days[k], default=None)]) == 0


def test_the_stocks_that_moved_to_txse_trade(stocks):
    # It fails when a stock of the table really ends, or when a table row is wrong: read stock_list._TXSE again.
    moved = [s for s in stocks if s.exchange == "TXSE"]
    assert {s.ticker for s in moved} == set(stock_list._TXSE)
    assert all(s.trades_now and s.listing_ended is None and s.new_ticker is None for s in moved)


def test_the_list_comes_in_time(stocks):
    start = time.monotonic()
    sync._sync(stock_list.stock_list)()
    assert time.monotonic() - start < 4  # with the connection; the goal for the query is 2 s
