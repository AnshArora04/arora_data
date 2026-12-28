"""income_statements(), balance_sheets() and cash_flow_statements(): the ticker and period checks, the read of each
table and the synthetic data of the notebook, with the database faked."""
import asyncio
import re
import warnings
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, _readers, forex, statements

# The tickers are prod labels. The rows are made up.
FUNCTIONS = [(statements.income_statements, statements._INCOME_SQL, statements.IncomeStatement, "income statements"),
             (statements.balance_sheets, statements._BALANCE_SQL, statements.BalanceSheet, "balance sheets"),
             (statements.cash_flow_statements, statements._CASH_FLOW_SQL, statements.CashFlowStatement,
              "cash flow statements")]
TABLES = {statements._INCOME_SQL: "fundamentals.income_statements",
          statements._BALANCE_SQL: "fundamentals.balance_sheets",
          statements._CASH_FLOW_SQL: "fundamentals.cash_flow_statements"}
SYNTHETIC = Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "fundamentals"


def row(model, ticker, period, end):
    values = dict.fromkeys(model.model_fields)
    values.update(ticker=ticker, period=period, fiscal_year=end.year, fiscal_quarter=None, period_end_date=end)
    return values


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        model = next(m for _, s, m, _ in FUNCTIONS if s == sql)
        ticker, period = args
        if ticker != "BRK-B":
            return []
        return [row(model, ticker, period, date(2024, 12, 31)),
                {**row(model, ticker, period, date(2025, 12, 31)), "reported_currency": "CAD"}]

    monkeypatch.setattr(statements, "_read", read)
    return reads


@pytest.mark.parametrize(("fn", "sql", "model", "kind"), FUNCTIONS)
def test_a_ticker_gives_its_rows_for_the_period_in_the_order_of_the_read(db, fn, sql, model, kind):
    found = asyncio.run(fn(" brk-b ", "quarterly"))
    assert [type(r) for r in found] == [model, model]
    assert [(r.ticker, r.period, r.period_end_date) for r in found] == [
        ("BRK-B", "quarterly", date(2024, 12, 31)), ("BRK-B", "quarterly", date(2025, 12, 31))]
    assert (found[0].reported_currency, found[1].reported_currency) == (None, "CAD")
    assert db == [(sql, "BRK-B", "quarterly")]


@pytest.mark.parametrize(("fn", "sql", "model", "kind"), FUNCTIONS)
def test_the_default_period_is_annual(db, fn, sql, model, kind):
    asyncio.run(fn("BRK-B"))
    assert db == [(sql, "BRK-B", "annual")]


@pytest.mark.parametrize(("fn", "sql", "model", "kind"), FUNCTIONS)
@pytest.mark.parametrize("period", ["ttm", "Annual", "", None])
def test_another_period_raises_before_any_read(db, fn, sql, model, kind, period):
    with pytest.raises(ValueError, match=f"^period must be one of annual, quarterly, not {re.escape(repr(period))}$"):
        asyncio.run(fn("BRK-B", period))
    assert db == []


@pytest.mark.parametrize(("fn", "sql", "model", "kind"), FUNCTIONS)
@pytest.mark.parametrize(("ticker", "key"), [("MSFT", "MSFT"), ("brk.a", "BRK-A"), ("", None), (" ", None), (5, None)])
def test_a_ticker_with_no_rows_raises(db, fn, sql, model, kind, ticker, key):
    with pytest.raises(ValueError, match=f"^{re.escape(repr(ticker))} has no stored annual {kind}$"):
        asyncio.run(fn(ticker))
    assert db == ([(sql, key, "annual")] if key else [])


@pytest.mark.parametrize(("sql", "model"), [(s, m) for _, s, m, _ in FUNCTIONS])
def test_each_read_selects_the_model_fields_by_ticker_and_period_oldest_first(sql, model):
    columns = [f for f in model.model_fields if f not in ("quote", "quote_date")]
    assert sql == (f"SELECT {', '.join(columns)} FROM {TABLES[sql]} WHERE ticker = $1 AND period = $2"  # noqa: S608 - the expected text
                   " ORDER BY period_end_date, fiscal_year, fiscal_quarter")


def test_the_synthetic_data_replaces_the_read_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    for obj, attr in [(_db, "_pool"), (statements, "_read"), (forex, "_stored"), (_readers, "_read_prices"),
                      (warnings, "formatwarning")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(SYNTHETIC))
    import _synthetic_statements as synthetic  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    synthetic.use()
    annual = asyncio.run(statements.income_statements("aapl"))
    quarters = asyncio.run(statements.balance_sheets("AAPL", "quarterly"))
    assert [r.fiscal_year for r in annual] == list(range(2016, 2026))
    assert {r.fiscal_quarter for r in annual} == {0}
    assert [r.fiscal_quarter for r in quarters[:5]] == [1, 2, 3, 4, 1] and len(quarters) == 40
    assert all(r.total_assets and r.total_assets > 0 for r in quarters)
    cash = asyncio.run(statements.cash_flow_statements("AAPL"))
    assert all(getattr(r, f) < 0 for r in cash for f in synthetic._PAYMENTS)  # a payment is negative, as in prod
    assert all(r.operating_cash_flow and r.operating_cash_flow > 0 for r in cash)
    assert asyncio.run(statements.income_statements("AAPL")) == annual  # the same on every call
    assert asyncio.run(statements.income_statements("MSFT")) != annual
    with pytest.warns(UserWarning, match="have no EUR rate"):  # the made-up pair starts in 2018
        eur = asyncio.run(statements.income_statements("AAPL", quote="EUR"))
    assert [r.revenue is None for r in eur] == [r.period_end_date.year < 2018 for r in annual]
    with pytest.raises(ValueError, match="^'ZZZZ' has no stored annual cash flow statements$"):
        asyncio.run(statements.cash_flow_statements("ZZZZ"))
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(_db._pool())


# quote: the database and forex() faked. EURUSD 1.1 on Friday 2024-12-27 (carried 4 days to 2024-12-31) and on
# 2025-06-30 (the read must reach back to the oldest period end, not only the newest); USDCAD
# 1.25 on 2025-12-31, so 1 CAD is 0.8 USD.
FX = {"EURUSD": [date(2024, 12, 27), date(2025, 6, 30)], "USDCAD": [date(2025, 12, 31)]}
FX_CLOSE = {"EURUSD": "1.1", "USDCAD": "1.25"}
AMOUNT = {statements.IncomeStatement: "revenue", statements.BalanceSheet: "total_assets",
          statements.CashFlowStatement: "free_cash_flow"}


@pytest.fixture
def quoted(monkeypatch):
    reads = []
    fx_bars = dict(FX)

    async def read(sql, *args):
        reads.append(args)
        model = next(m for _, s, m, _ in FUNCTIONS if s == sql)
        out = []
        for end, currency, amount in ((date(2024, 12, 31), "EUR", "100"), (date(2025, 12, 31), "CAD", "200"),
                                      (date(2026, 6, 30), "USD", "7")):
            r = {**row(model, args[0], args[1], end), "reported_currency": currency, AMOUNT[model]: Decimal(amount)}
            if model is statements.IncomeStatement:
                r.update(eps=Decimal("2"), weighted_average_shs_out=Decimal("50"), shares_diluted=Decimal("51"))
            out.append(r)
        return out

    async def stored():
        return set(FX)

    async def read_prices(table, symbol, start, end):
        close = Decimal(FX_CLOSE[symbol])
        return [_readers.PriceBar(date=d, open=Decimal(9), high=close, low=close, close=close, volume=None, vwap=None,
                                  currency=None) for d in fx_bars.get(symbol, []) if start <= d <= end]

    monkeypatch.setattr(statements, "_read", read)
    monkeypatch.setattr(forex, "_stored", stored)
    monkeypatch.setattr(_readers, "_read_prices", read_prices)
    return reads, fx_bars


@pytest.mark.parametrize(("fn", "sql", "model", "kind"), FUNCTIONS)
def test_a_quote_converts_every_amount_at_the_period_end_rate(quoted, fn, sql, model, kind):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        found = asyncio.run(fn("brk.b", quote=" usd "))
    field = AMOUNT[model]
    assert [(r.period_end_date, r.reported_currency, getattr(r, field), r.quote, r.quote_date) for r in found] == [
        (date(2024, 12, 31), "EUR", Decimal("110.0"), "USD", date(2024, 12, 27)),  # carried 4 days
        (date(2025, 12, 31), "CAD", Decimal("160.0"), "USD", date(2025, 12, 31)),
        (date(2026, 6, 30), "USD", Decimal("7"), "USD", None)]  # already in quote
    assert quoted[0] == [("BRK-B", "annual")]
    if model is statements.IncomeStatement:  # eps is money for each share; the share counts are not amounts
        assert [(r.eps, r.weighted_average_shs_out, r.shares_diluted) for r in found[:2]] == [
            (Decimal("2.20"), Decimal("50"), Decimal("51")), (Decimal("1.60"), Decimal("50"), Decimal("51"))]


@pytest.mark.parametrize(("fn", "sql", "model", "kind"), FUNCTIONS)
def test_a_row_with_no_rate_in_7_days_keeps_its_row_with_no_amounts_and_1_warning(quoted, fn, sql, model, kind):
    quoted[1]["EURUSD"] = [date(2024, 12, 23)]  # 8 days before the period end: too old to carry
    with pytest.warns(UserWarning) as got:
        found = asyncio.run(fn("BRK-B", quote="USD"))
    assert [str(w.message) for w in got] == [
        f"1 {kind} of BRK-B have no USD rate in the 7 days up to their period end: their amounts are None"]
    first = found[0]
    assert (getattr(first, AMOUNT[model]), first.quote, first.quote_date, first.reported_currency) == (
        None, "USD", None, "EUR")
    assert getattr(found[1], AMOUNT[model]) == Decimal("160.0")
    if model is statements.IncomeStatement:
        assert (first.eps, first.weighted_average_shs_out) == (None, Decimal("50"))


@pytest.mark.parametrize(("fn", "sql", "model", "kind"), FUNCTIONS)
def test_a_row_before_the_first_rate_keeps_its_row_with_no_amounts(quoted, fn, sql, model, kind):
    quoted[1]["EURUSD"] = [date(2025, 1, 2)]
    with pytest.warns(UserWarning, match=f"^1 {kind} of BRK-B have no USD rate"):
        found = asyncio.run(fn("BRK-B", quote="USD"))
    assert [getattr(r, AMOUNT[model]) for r in found] == [None, Decimal("160.0"), Decimal("7")]


@pytest.mark.parametrize(("fn", "sql", "model", "kind"), FUNCTIONS)
def test_a_null_reported_currency_with_a_quote_raises(quoted, monkeypatch, fn, sql, model, kind):
    read = statements._read

    async def one_null(sql, *args):
        return [{**r, "reported_currency": None if i == 1 else r["reported_currency"]}
                for i, r in enumerate(await read(sql, *args))]

    monkeypatch.setattr(statements, "_read", one_null)
    with pytest.raises(ValueError, match=f"^1 {kind} of BRK-B have no reported_currency: leave quote out$"):
        asyncio.run(fn("BRK-B", quote="EUR"))
    assert asyncio.run(fn("BRK-B"))[1].reported_currency is None  # no quote: served as stored


@pytest.mark.parametrize(("fn", "sql", "model", "kind"), FUNCTIONS)
@pytest.mark.parametrize("quote", ["XAU", "ALL", "", 5])
def test_a_bad_quote_raises_before_the_read(quoted, fn, sql, model, kind, quote):
    with pytest.raises(ValueError, match="use a currency that forex\\(\\) can price, or None for the stored amounts"):
        asyncio.run(fn("BRK-B", quote=quote))
    assert quoted[0] == []


@pytest.mark.parametrize(("fn", "sql", "model", "kind"), FUNCTIONS)
def test_no_quote_gives_the_stored_amounts(quoted, fn, sql, model, kind):
    found = asyncio.run(fn("BRK-B"))
    assert [(getattr(r, AMOUNT[model]), r.quote, r.quote_date) for r in found] == [
        (Decimal("100"), None, None), (Decimal("200"), None, None), (Decimal("7"), None, None)]
