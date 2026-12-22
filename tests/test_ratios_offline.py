"""financial_ratios(), financial_ratios_ttm(), key_metrics() and key_metrics_ttm(): the ticker check, the read of each
table and the synthetic data of the notebook, with the database faked."""
import asyncio
import re
import warnings
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, _fxconv, _readers, forex, ratios

# The tickers are prod labels. The rows are made up.
FUNCTIONS = [
    (ratios.financial_ratios, ratios._RATIOS_SQL, ratios.FinancialRatios, "annual ratios",
     "financial_ratios WHERE ticker = $1 AND period = 'annual' ORDER BY fiscal_year"),
    (ratios.financial_ratios_ttm, ratios._RATIOS_TTM_SQL, ratios.FinancialRatiosTtm, "TTM ratios",
     "financial_ratios_ttm WHERE ticker = $1 ORDER BY date"),
    (ratios.key_metrics, ratios._METRICS_SQL, ratios.KeyMetrics, "annual key metrics",
     "key_metrics WHERE ticker = $1 AND period = 'annual' ORDER BY fiscal_year"),
    (ratios.key_metrics_ttm, ratios._METRICS_TTM_SQL, ratios.KeyMetricsTtm, "TTM key metrics",
     "key_metrics_ttm WHERE ticker = $1 ORDER BY date")]
IDS = [f.__name__ for f, *_ in FUNCTIONS]
SYNTHETIC = Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "fundamentals"


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        model = next(m for _, s, m, *_ in FUNCTIONS if s == sql)
        if args[0] != "BRK-B":
            return []
        rows = [dict.fromkeys(model.model_fields), dict.fromkeys(model.model_fields)]
        for row, on in zip(rows, (date(2025, 6, 1), date(2025, 6, 8)), strict=True):
            row.update(ticker="BRK-B", date=on, current_ratio=Decimal("1.5"))
            if "fiscal_year" in row:
                row.update(period="annual", fiscal_year=on.year)
        rows[1]["current_ratio"] = None
        return rows

    monkeypatch.setattr(ratios, "_read", read)
    return reads


@pytest.mark.parametrize(("fn", "sql", "model", "kind", "tail"), FUNCTIONS, ids=IDS)
def test_a_ticker_gives_its_rows_in_the_order_of_the_read(db, fn, sql, model, kind, tail):
    found = asyncio.run(fn(" brk-b "))
    assert [type(r) for r in found] == [model, model]
    assert [(r.ticker, r.date, r.current_ratio) for r in found] == [
        ("BRK-B", date(2025, 6, 1), Decimal("1.5")), ("BRK-B", date(2025, 6, 8), None)]
    assert db == [(sql, "BRK-B")]


@pytest.mark.parametrize(("fn", "sql", "model", "kind", "tail"), FUNCTIONS, ids=IDS)
@pytest.mark.parametrize(("ticker", "key"), [("MSFT", "MSFT"), ("brk.a", "BRK-A"), ("", None), (" ", None), (5, None)])
def test_a_ticker_with_no_rows_raises(db, fn, sql, model, kind, tail, ticker, key):
    with pytest.raises(ValueError, match=f"^{re.escape(repr(ticker))} has no stored {kind}$"):
        asyncio.run(fn(ticker))
    assert db == ([(sql, key)] if key else [])


@pytest.mark.parametrize(("fn", "sql", "model", "kind", "tail"), FUNCTIONS, ids=IDS)
def test_each_read_selects_the_model_fields_from_its_table_oldest_first(fn, sql, model, kind, tail):
    columns = [f for f in model.model_fields if f not in ("quote", "quote_date")]
    assert sql == f"SELECT {', '.join(columns)} FROM fundamentals.{tail}"  # noqa: S608 - the expected text


def test_the_synthetic_data_replaces_the_read_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    for obj, attr in [(_db, "_pool"), (ratios, "_read"), (forex, "_stored"), (_readers, "_read_prices"),
                      (warnings, "formatwarning")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(SYNTHETIC))
    import _synthetic_ratios as synthetic  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    synthetic.use()
    annual = asyncio.run(ratios.financial_ratios("aapl"))
    weeks = asyncio.run(ratios.key_metrics_ttm("AAPL"))
    assert [(r.fiscal_year, r.date) for r in annual] == [(y, date(y, 12, 31)) for y in range(2016, 2026)]
    assert [r.date for r in weeks] == [date(2026, 4, 12) + (date(2026, 4, 19) - date(2026, 4, 12)) * i for i in range(30)]
    assert all(r.market_cap and r.market_cap > 0 for r in weeks)
    assert all(r.net_profit_margin is not None and -1 < r.net_profit_margin < 1 for r in annual)
    assert asyncio.run(ratios.financial_ratios("AAPL")) == annual  # the same on every call
    assert asyncio.run(ratios.financial_ratios("MSFT")) != annual
    with pytest.raises(ValueError, match="^'ZZZZ' has no stored TTM ratios$"):
        asyncio.run(ratios.financial_ratios_ttm("ZZZZ"))
    with pytest.warns(UserWarning, match="have no EUR rate"):  # the made-up pair starts in 2018
        eur = asyncio.run(ratios.key_metrics("AAPL", quote="EUR"))
    usd = asyncio.run(ratios.key_metrics("AAPL"))
    assert [(r.date.year < 2018, r.market_cap) for r in eur] == [
        (s.date.year < 2018, None if s.date.year < 2018 else _fxconv.times(s.market_cap or Decimal(0), Decimal("0.8")))
        for s in usd]
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(_db._pool())
