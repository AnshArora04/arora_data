"""Read-only checks of the quote of enterprise_values(), dividends() and valuation() against prod. Skipped when there is no login. The
tickers of the guards are found at run time: no stored value is named here."""
import re
import warnings
from datetime import date, timedelta
from decimal import Decimal

import pytest

from arora_data import _db, _fxconv, dividends, enterprise_values as ev, ratios, stock, sync, valuation
from arora_data.dates import today_et

pytestmark = pytest.mark.skipif(not _db._found_dsn(), reason="no login")
CASES = [(ev.enterprise_values, ev._AMOUNTS), (dividends.dividends, dividends._AMOUNTS)]


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def quoted(fn, ticker, quote):
    with warnings.catch_warnings(record=True):  # the rows with no amounts are checked in the tests
        warnings.simplefilter("always")
        return sync._sync(fn)(ticker, quote=quote)


@pytest.mark.parametrize(("fn", "amounts"), CASES, ids=["enterprise_values", "dividends"])
def test_a_usd_row_in_eur_is_the_stored_amount_times_the_rate(fn, amounts):
    stored, eur = sync._sync(fn)("AAPL"), quoted(fn, "AAPL", "EUR")
    days = [getattr(r, amounts.day) for r in stored]
    rate = {b.date: b.close for b in sync.forex("USD", "EUR", min(days) - timedelta(days=14), today_et())}
    assert len(eur) == len(stored) and sum(r.quote_date is not None for r in eur) > len(eur) / 2
    for s, e in zip(stored, eur, strict=True):
        want = {f: None if e.quote_date is None or getattr(s, f) is None
                else _fxconv.times(getattr(s, f), rate[e.quote_date]) for f in amounts.money}
        assert e.model_dump() == {**s.model_dump(), **want, "quote": "EUR", "quote_date": e.quote_date}


def test_enterprise_values_in_another_currency_come_near_the_usd_close():
    # A CAD reporter with a USD bar: its price in USD is near the USD close, thus the label and the rate agree.
    rows = query("SELECT ticker FROM fundamentals.key_metrics WHERE reported_currency = 'CAD' AND period = 'annual'"
                 " GROUP BY ticker HAVING count(*) > 5 ORDER BY ticker LIMIT 8")
    near = []
    for r in rows:
        closes = {c["date"]: c["usd_close"] for c in query(ev._CURRENCY_SQL, r["ticker"], date.min, date.max)}
        near += [abs(e.stock_price / closes[e.date] - 1) < 0.05 for e in quoted(ev.enterprise_values, r["ticker"], "USD")
                 if e.quote_date and e.stock_price and closes[e.date]]
    assert len(near) > 5 and sum(near) > 0.8 * len(near), near


def test_the_guard_finds_the_usd_prices_under_another_currency():
    # Each row not in USD whose price is the USD close to 0.1 %: the guard must drop it, and the drop must be rare.
    found = query("""
SELECT e.ticker, e.date FROM market.enterprise_values e
  JOIN (SELECT DISTINCT ticker, date FROM fundamentals.key_metrics
         WHERE period = 'annual' AND reported_currency <> 'USD') k USING (ticker, date)
 CROSS JOIN LATERAL (SELECT close * split_factor AS usd FROM market.daily_prices p
                      WHERE p.ticker = e.ticker AND p.region = 'us' AND p.date <= e.date AND p.date > e.date - 8
                      ORDER BY p.date DESC LIMIT 1) p
 WHERE e.period = 'annual' AND abs(e.stock_price / nullif(p.usd, 0) - 1) < 0.001""")
    assert 0 < len(found) < 20  # 0: the data has no such row now, thus this test checks nothing
    for ticker in {r["ticker"] for r in found}:
        dropped = {r.date for r in quoted(ev.enterprise_values, ticker, "EUR") if r.enterprise_value is None}
        wrong = {r["date"] for r in found if r["ticker"] == ticker}
        assert wrong <= dropped
        with pytest.warns(UserWarning, match="have a USD price under another currency"):
            metrics = sync._sync(ratios.key_metrics)(ticker, quote="EUR")
        assert {r.date for r in metrics if r.market_cap is None and r.enterprise_value is None} >= wrong
        assert any(r.working_capital is not None for r in metrics if r.date in wrong)


def test_valuation_converts_a_company_with_another_currency():
    # The newest row with a currency other than USD: each amount times the rate of its date. The ratios stay.
    (row,) = query("SELECT ticker, date FROM market.valuation_snapshots WHERE reported_currency <> 'USD'"
                   " AND date > $1 AND market_cap > 0 AND enterprise_value IS NOT NULL ORDER BY date DESC, ticker LIMIT 1",
                   today_et() - timedelta(days=30))
    (stored,) = sync._sync(valuation.valuation)(row["ticker"], row["date"], row["date"])
    (usd,) = sync._sync(valuation.valuation)(row["ticker"], row["date"], row["date"], quote="USD")
    assert stored.reported_currency is not None and usd.quote_date is not None
    rate = {b.date: b.close for b in sync.forex(stored.reported_currency, "USD", row["date"] - timedelta(days=7), row["date"])}
    assert usd.quote_date == max(rate)
    want = {f: _fxconv.times(getattr(stored, f), rate[usd.quote_date]) for f in valuation._AMOUNTS.money}
    assert usd.model_dump() == {**stored.model_dump(), **want, "quote": "USD", "quote_date": usd.quote_date}


def test_most_dividends_of_large_payers_have_a_known_currency_from_2015():
    for ticker in ("AAPL", "KO", "JPM"):
        rows = [r for r in quoted(dividends.dividends, ticker, "EUR") if date(2015, 1, 1) <= r.ex_date < today_et()]
        assert len(rows) > 20 and all(r.dividend for r in rows), ticker


def test_the_price_step_is_the_step_from_the_last_bar_before_the_ex_date():
    start, end = date(2019, 12, 1), date(2021, 1, 31)  # with a 4:1 split of AAPL between 2 dividends
    bars = sync._sync(stock.stock)("AAPL", start, end)
    steps = query(dividends._STEP_SQL, "AAPL", date(2020, 1, 1), end)
    assert len(steps) == 4
    for s in steps:
        i = next(i for i, b in enumerate(bars) if b.date == s["ex_date"])
        before, on = bars[i - 1], bars[i]
        assert before.close is not None and before.total_return_factor and on.total_return_factor
        want = before.close * before.split_factor / on.split_factor * (1 - before.total_return_factor / on.total_return_factor)
        assert abs(s["step"] - want) < Decimal("1e-8") and s["currency"] == on.currency, s["ex_date"]


def test_the_currency_read_takes_only_usd_bars_and_only_1_currency_for_a_date():
    # The SQL of the function on made-up rows in place of its 3 tables. The newest bar is in CAD, thus it must not count.
    # The quarterly rows must not count: each has another price or currency on the date of an annual row.
    made_up = """
WITH ev(ticker, date, period, stock_price) AS (VALUES ('ZZ', date '2025-06-30', 'annual', 9.0),
       ('ZZ', date '2025-06-30', 'quarterly', 7.0), ('ZZ', date '2025-12-31', 'annual', 8.0)),
     km(ticker, date, period, reported_currency) AS (VALUES
       ('ZZ', date '2025-06-30', 'annual', 'CAD'), ('ZZ', date '2025-06-30', 'annual', 'CAD'),
       ('ZZ', date '2025-06-30', 'quarterly', 'USD'),
       ('ZZ', date '2025-12-31', 'annual', 'CAD'), ('ZZ', date '2025-12-31', 'annual', 'USD')),
     px(ticker, date, region, currency, close, split_factor) AS (VALUES
       ('ZZ', date '2025-06-27', 'us', 'USD', 20.0, 0.5), ('ZZ', date '2025-06-30', 'us', 'CAD', 28.0, 0.5),
       ('ZZ', date '2025-12-31', 'us', 'CAD', 30.0, 1.0))"""
    sql = ev._CURRENCY_SQL
    for table, name in (("market.enterprise_values", "ev"), ("fundamentals.key_metrics", "km"), ("market.daily_prices", "px")):
        assert sql.count(table) == 1
        sql = sql.replace(table, name)
    rows = query(made_up + sql + " ORDER BY e.date", "ZZ", date.min, date.max)
    assert [tuple(r.values()) for r in rows] == [
        (date(2025, 6, 30), Decimal(9), "CAD", Decimal(10)), (date(2025, 12, 31), Decimal(8), None, None)]


@pytest.mark.parametrize("sql", [ev._CURRENCY_SQL, dividends._STEP_SQL], ids=["enterprise_values", "dividends"])
def test_the_reads_of_the_quote_are_index_backed(sql):
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}", "AAPL", date.min, date.max))
    # The empty partitions of future years get a Seq Scan of 0 rows.
    seq = re.findall(r"Seq Scan on (\S+)", plan)
    assert "Index" in plan and all(t[-4:].isdigit() and int(t[-4:]) > today_et().year for t in seq), plan
