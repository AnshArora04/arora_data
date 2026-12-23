"""The quote of enterprise_values(), dividends() and valuation(): the source of the currency, the 2 guards, the rows with no amounts and
the errors, with the database faked. The rows are made up."""
import asyncio
import warnings
from datetime import date
from decimal import Decimal

import pytest

from arora_data import _readers, dividends, enterprise_values as ev, forex, valuation

# 1 EUR is 2 USD and 1 USD is 4 CAD at the close of each day in DAYS. A day after DAYS has no rate for 7 days or more.
D1, D2, D3 = DAYS = [date(2024, 12, 31), date(2025, 6, 30), date(2025, 12, 31)]
LATE = date(2026, 3, 2)
CLOSES = {"EURUSD": Decimal(2), "USDCAD": Decimal(4)}


@pytest.fixture
def db(monkeypatch):
    """The answer of each SQL text (fill it in the test) and the reads."""
    tables, reads = {}, []

    async def read(sql, *args):
        reads.append((sql, *args))
        return [dict(r) for r in tables[sql]]

    async def pairs():
        return set(CLOSES)

    async def prices(table, symbol, start, end):
        close = CLOSES[symbol]
        return [_readers.PriceBar(date=d, open=Decimal(9), high=Decimal(9), low=close, close=close, volume=None, vwap=None,
                                  currency=None) for d in DAYS if start <= d <= end]

    for module in (ev, dividends, valuation):
        monkeypatch.setattr(module, "_read", read)
    monkeypatch.setattr(forex, "_stored", pairs)
    monkeypatch.setattr(_readers, "_read_prices", prices)
    return tables, reads


def value(day, price="10"):
    return {"date": day, "stock_price": Decimal(price), "number_of_shares": 7, "market_capitalization": Decimal(70),
            "minus_cash": Decimal(20), "add_total_debt": None, "enterprise_value": Decimal(50)}


def currency(day, code, usd_close=None, price="10"):
    return {"date": day, "stock_price": Decimal(price), "currency": code, "usd_close": None if usd_close is None else Decimal(usd_close)}


def run(call):
    """The rows and the texts of the warnings."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        return asyncio.run(call), [(str(w.message), w.filename) for w in caught]


def test_enterprise_values_uses_the_currency_of_the_same_date(db):
    tables, reads = db
    tables[ev._ENTERPRISE_VALUES_SQL] = [value(D1), value(D2), value(D3)]
    tables[ev._CURRENCY_SQL] = [currency(D3, "USD", "10"), currency(D1, "EUR", "20"), currency(D2, "CAD")]
    rows, warned = run(ev.enterprise_values("zz.b", quote=" usd "))
    assert warned == []
    assert [(r.date, r.stock_price, r.market_capitalization, r.minus_cash, r.add_total_debt, r.enterprise_value,
             r.number_of_shares, r.quote, r.quote_date) for r in rows] == [
        (D1, 20, 140, 40, None, 100, 7, "USD", D1), (D2, Decimal("2.5"), Decimal("17.5"), 5, None, Decimal("12.5"), 7, "USD", D2),
        (D3, 10, 70, 20, None, 50, 7, "USD", None)]  # a USD price that is the USD close is not an exception
    assert reads == [(sql, "ZZ-B", date.min, date.max) for sql in (ev._ENTERPRISE_VALUES_SQL, ev._CURRENCY_SQL)]


@pytest.mark.parametrize(("price", "kept"), [("10.009", False), ("9.991", False), ("10.02", True), ("9.98", True)])
def test_a_usd_price_under_another_currency_gives_no_amounts(db, price, kept):
    tables, _ = db
    tables[ev._ENTERPRISE_VALUES_SQL] = [value(D1, price)]
    tables[ev._CURRENCY_SQL] = [currency(D1, "CAD", "10", price)]
    (row,), warned = run(ev.enterprise_values("ZZ-B", quote="USD"))
    assert (row.enterprise_value is not None, warned == []) == (kept, kept)


def test_a_row_with_no_price_keeps_its_label(db):
    tables, _ = db
    tables[ev._ENTERPRISE_VALUES_SQL] = [{**value(D1), "stock_price": None}]
    tables[ev._CURRENCY_SQL] = [{**currency(D1, "CAD", "10"), "stock_price": None}]
    (row,), warned = run(ev.enterprise_values("ZZ-B", quote="USD"))
    assert (row.stock_price, row.enterprise_value, row.quote_date, warned) == (None, Decimal("12.5"), D1, [])


def test_enterprise_values_with_no_currency_or_no_rate_have_no_amounts_and_2_warnings(db):
    tables, _ = db
    tables[ev._ENTERPRISE_VALUES_SQL] = [value(D1), value(D2), value(LATE)]
    tables[ev._CURRENCY_SQL] = [currency(D1, None, "10"), currency(LATE, "EUR")]  # D2 is not in the read at all
    rows, warned = run(ev.enterprise_values("ZZ-B", quote="USD"))
    assert [text for text, _ in warned] == [
        "2 enterprise values of ZZ-B have no known currency (no key_metrics() row or 2 currencies on their date, or"
        " a USD price under another currency): their amounts are None",
        "1 enterprise values of ZZ-B have no USD rate in the 7 days up to their date: their amounts are None"]
    assert [(r.stock_price, r.enterprise_value, r.number_of_shares, r.quote, r.quote_date) for r in rows] == [
        (None, None, 7, "USD", None)] * 3


def dividend(day, amount="1"):
    return {"ex_date": day, "record_date": None, "payment_date": None, "declaration_date": None,
            "dividend": Decimal(amount), "adj_dividend": Decimal(amount) / 4, "yield_pct": Decimal("0.7"), "frequency": None}


def step(day, amount, code="USD"):
    return {"ex_date": day, "currency": code, "step": None if amount is None else Decimal(amount)}


def test_dividends_uses_the_currency_of_the_bar_and_the_rate_of_the_ex_date(db):
    tables, reads = db
    tables[dividends._DIVIDENDS_SQL] = [dividend(D1), dividend(D2, "2")]
    tables[dividends._STEP_SQL] = [step(D2, "9"), step(D1, "0.5")]  # half is enough; a larger step (DV1) too
    rows, warned = run(dividends.dividends("zz.b", quote="eur"))
    assert warned == []
    assert [(r.ex_date, r.dividend, r.adj_dividend, r.yield_pct, r.quote, r.quote_date) for r in rows] == [
        (D1, Decimal("0.5"), Decimal("0.125"), Decimal("0.7"), "EUR", D1),
        (D2, 1, Decimal("0.25"), Decimal("0.7"), "EUR", D2)]
    assert reads == [(sql, "ZZ-B", date.min, date.max) for sql in (dividends._DIVIDENDS_SQL, dividends._STEP_SQL)]


@pytest.mark.parametrize("quote", ["EUR", "USD"])
def test_a_dividend_that_the_price_does_not_show_has_no_amount(db, quote):
    tables, _ = db
    tables[dividends._DIVIDENDS_SQL] = [dividend(D1), dividend(D2), dividend(D3)]
    tables[dividends._STEP_SQL] = [step(D1, "0.49"), step(D2, None)]  # D3 has no bar
    rows, warned = run(dividends.dividends("ZZ-B", quote=quote))  # USD too: the amount can be in another currency
    assert [text for text, _ in warned] == [
        "3 dividends of ZZ-B have no known currency (no bar on their ex_date, or no price step that shows them): their"
        " amounts are None"]
    assert [(r.dividend, r.adj_dividend, r.yield_pct, r.quote, r.quote_date) for r in rows] == [
        (None, None, Decimal("0.7"), quote, None)] * 3


def snapshot(day, code):
    return {"date": day, "trailing_pe": Decimal(12), "peg_ratio": None, "price_to_book": Decimal(2), "price_to_sales": Decimal(3),
            "ev_to_ebitda": Decimal(4), "ev_to_revenue": Decimal(5), "enterprise_value": Decimal(50), "market_cap": Decimal(70),
            "reported_currency": code}


def test_valuation_converts_the_2_amounts_at_the_close_of_the_date(db):
    tables, reads = db
    tables[valuation._VALUATION_SQL] = [snapshot(D1, "EUR"), snapshot(D2, "CAD"), snapshot(D3, "USD")]
    rows, warned = run(valuation.valuation("zz.b", quote=" usd "))
    assert warned == []
    assert [(r.date, r.enterprise_value, r.market_cap, r.reported_currency, r.quote, r.quote_date) for r in rows] == [
        (D1, 100, 140, "EUR", "USD", D1), (D2, Decimal("12.5"), Decimal("17.5"), "CAD", "USD", D2), (D3, 50, 70, "USD", "USD", None)]
    assert {(r.trailing_pe, r.peg_ratio, r.price_to_book, r.price_to_sales, r.ev_to_ebitda, r.ev_to_revenue) for r in rows} == {
        (12, None, 2, 3, 4, 5)}  # a ratio has no currency
    assert reads == [(valuation._VALUATION_SQL, "ZZ-B", date.min, date.max)]


@pytest.mark.parametrize("quote", ["EUR", "USD"])
def test_a_valuation_with_no_currency_or_no_rate_has_no_amounts(db, quote):
    tables, _ = db
    tables[valuation._VALUATION_SQL] = [snapshot(D1, None), snapshot(LATE, "CAD")]
    rows, warned = run(valuation.valuation("ZZ-B", quote=quote))  # USD too: None does not mean USD
    assert [text for text, _ in warned] == [
        "1 valuations of ZZ-B have no reported_currency: their amounts are None",
        f"1 valuations of ZZ-B have no {quote} rate in the 7 days up to their date: their amounts are None"]
    assert [(r.enterprise_value, r.market_cap, r.trailing_pe, r.quote, r.quote_date) for r in rows] == [
        (None, None, 12, quote, None)] * 2


@pytest.mark.parametrize(("call", "sql"), [(ev.enterprise_values, ev._ENTERPRISE_VALUES_SQL),
                                           (dividends.dividends, dividends._DIVIDENDS_SQL),
                                           (valuation.valuation, valuation._VALUATION_SQL)], ids=["ev", "dividends", "valuation"])
def test_a_bad_quote_raises_before_the_read_and_no_rows_need_no_second_read(db, call, sql):
    tables, reads = db
    with pytest.raises(ValueError, match="or None for the stored amounts$"):
        asyncio.run(call("ZZ-B", quote="XXX"))
    assert reads == []
    tables[sql] = []
    assert asyncio.run(call("ZZ-B", quote="EUR")) == []
    assert [r[0] for r in reads] == [sql]
