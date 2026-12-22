"""financial_growth() and owner_earnings(): the ticker and period checks, the read of each table and the synthetic
data of the notebook, with the database faked."""
import asyncio
import re
import warnings
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, _fxconv, _readers, forex, growth

# The tickers are prod labels. The rows are made up.
SYNTHETIC = Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "fundamentals"
MODELS = {growth._GROWTH_SQL: growth.FinancialGrowth, growth._OWNER_SQL: growth.OwnerEarnings}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        ticker, period = args
        if ticker != "BRK-B":
            return []
        rows = [dict.fromkeys(MODELS[sql].model_fields) for _ in range(2)]
        for row, year in zip(rows, (2024, 2025), strict=True):
            row.update(ticker=ticker, period=period, fiscal_year=year, date=date(year, 3, 31), reported_currency="USD")
        rows[0]["reported_currency"] = None
        return rows

    monkeypatch.setattr(growth, "_read", read)
    return reads


@pytest.mark.parametrize(("call", "sql", "period"), [
    (growth.financial_growth, growth._GROWTH_SQL, "annual"),
    (lambda t: growth.financial_growth(t, "quarterly"), growth._GROWTH_SQL, "quarterly"),
    (growth.owner_earnings, growth._OWNER_SQL, "quarterly")], ids=["growth", "growth-q", "owner"])
def test_a_ticker_gives_its_rows_for_the_period_in_the_order_of_the_read(db, call, sql, period):
    found = asyncio.run(call(" brk-b "))
    assert [type(r) for r in found] == [MODELS[sql]] * 2
    assert [(r.ticker, r.period, r.fiscal_year, r.reported_currency) for r in found] == [
        ("BRK-B", period, 2024, None), ("BRK-B", period, 2025, "USD")]
    assert db == [(sql, "BRK-B", period)]


@pytest.mark.parametrize("period", ["ttm", "Annual", "", None])
def test_another_growth_period_raises_before_any_read(db, period):
    with pytest.raises(ValueError, match=f"^period must be one of annual, quarterly, not {re.escape(repr(period))}$"):
        asyncio.run(growth.financial_growth("BRK-B", period))
    assert db == []


@pytest.mark.parametrize(("call", "sql", "message"), [
    (growth.financial_growth, growth._GROWTH_SQL, "has no stored annual growth rates"),
    (growth.owner_earnings, growth._OWNER_SQL, "has no stored owner earnings")], ids=["growth", "owner"])
@pytest.mark.parametrize(("ticker", "key"), [("MSFT", "MSFT"), ("brk.a", "BRK-A"), ("", None), (" ", None), (5, None)])
def test_a_ticker_with_no_rows_raises(db, call, sql, message, ticker, key):
    with pytest.raises(ValueError, match=f"^{re.escape(repr(ticker))} {message}$"):
        asyncio.run(call(ticker))
    period = "annual" if sql == growth._GROWTH_SQL else "quarterly"
    assert db == ([(sql, key, period)] if key else [])


@pytest.mark.parametrize(("sql", "table"), [(growth._GROWTH_SQL, "financial_growth"),
                                            (growth._OWNER_SQL, "owner_earnings")])
def test_each_read_selects_the_model_fields_by_ticker_and_period_oldest_first(sql, table):
    fields = ", ".join(f for f in MODELS[sql].model_fields if f not in ("quote", "quote_date"))
    assert sql == (f"SELECT {fields} FROM fundamentals.{table}"  # noqa: S608 - the expected text
                   " WHERE ticker = $1 AND period = $2 ORDER BY fiscal_year, fiscal_quarter")


def test_the_synthetic_data_replaces_the_read_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    for obj, attr in [(_db, "_pool"), (growth, "_read"), (forex, "_stored"), (_readers, "_read_prices"),
                      (warnings, "formatwarning")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(SYNTHETIC))
    import _synthetic_growth as synthetic  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    synthetic.use()
    annual = asyncio.run(growth.financial_growth("aapl"))
    quarters = asyncio.run(growth.financial_growth("AAPL", "quarterly"))
    owner = asyncio.run(growth.owner_earnings("AAPL"))
    assert [(r.fiscal_year, r.date) for r in annual] == [(y, date(y, 12, 31)) for y in range(2016, 2026)]
    ends = [(1, 3, 31), (2, 6, 30), (3, 9, 30), (4, 12, 31)]  # the 4 fiscal quarters of each year
    assert [(r.period, r.fiscal_quarter, r.date) for r in quarters] == [
        ("quarterly", q, date(y, m, d)) for y in range(2016, 2026) for q, m, d in ends]
    assert [(r.period, r.fiscal_quarter, r.date) for r in owner] == [
        ("quarterly", q, date(y, m, d)) for y in range(2016, 2026) for q, m, d in ends]
    assert all(r.revenue_growth is not None and abs(r.revenue_growth) < 1 for r in annual)
    assert all(r.owners_earnings and r.owners_earnings > Decimal(0) for r in owner)
    assert asyncio.run(growth.financial_growth("AAPL")) == annual  # the same on every call
    assert asyncio.run(growth.financial_growth("MSFT")) != annual
    with pytest.raises(ValueError, match="^'ZZZZ' has no stored owner earnings$"):
        asyncio.run(growth.owner_earnings("ZZZZ"))
    with pytest.warns(UserWarning, match="have no EUR rate"):  # the made-up pair starts in 2018
        eur = asyncio.run(growth.owner_earnings("AAPL", quote="EUR"))
    usd = asyncio.run(growth.owner_earnings("AAPL"))
    assert [(r.date.year < 2018, r.owners_earnings) for r in eur] == [
        (s.date.year < 2018, None if s.date.year < 2018 else _fxconv.times(s.owners_earnings or Decimal(0), Decimal("0.8")))
        for s in usd]
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(_db._pool())
