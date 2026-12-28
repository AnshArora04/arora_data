"""valuation(): the SQL and its arguments, the ticker key, the open range, the row mapping and the ticker with no row,
with the database faked."""
import asyncio
import warnings
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _readers, forex, valuation

# Made-up rows in the shape of the table: one with a loss (negative P/E, no PEG), one with all the ratios.
ROWS = [
    {"date": date(2026, 12, 17), "trailing_pe": Decimal("-12.5"), "peg_ratio": None, "price_to_book": Decimal("2.0"),
     "price_to_sales": Decimal("1.5"), "ev_to_ebitda": Decimal("-30.0"), "ev_to_revenue": Decimal("1.8"),
     "enterprise_value": Decimal("1200.00"), "market_cap": Decimal("1000.00"), "reported_currency": "CAD"},
    {"date": date(2026, 12, 18), "trailing_pe": Decimal("20"), "peg_ratio": Decimal("1.1"), "price_to_book": None,
     "price_to_sales": None, "ev_to_ebitda": None, "ev_to_revenue": None, "enterprise_value": None, "market_cap": None,
     "reported_currency": None},
]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        assert sql == valuation._VALUATION_SQL
        return [dict(r) for r in ROWS] if args[0] == "AAPL" else []

    monkeypatch.setattr(valuation, "_read", read)
    return reads


def test_valuation_gives_the_stored_rows_with_the_ticker_and_no_limit_by_default(db):
    got = asyncio.run(valuation.valuation(" aapl "))
    assert [r.model_dump() for r in got] == [{"ticker": "AAPL", **r, "quote": None, "quote_date": None} for r in ROWS]
    assert db == [(valuation._VALUATION_SQL, "AAPL", date.min, date.max)]


def test_valuation_range_and_ticker_key(db):
    asyncio.run(valuation.valuation("brk.b", date(2026, 1, 1), date(2026, 12, 31)))
    asyncio.run(valuation.valuation("AAPL", end=date(2026, 12, 31)))
    asyncio.run(valuation.valuation("AAPL", date(2026, 1, 1)))
    assert db == [(valuation._VALUATION_SQL, "BRK-B", date(2026, 1, 1), date(2026, 12, 31)),
                  (valuation._VALUATION_SQL, "AAPL", date.min, date(2026, 12, 31)),
                  (valuation._VALUATION_SQL, "AAPL", date(2026, 1, 1), date.max)]


def test_valuation_sql_reads_one_ticker_in_the_range_oldest_first():
    assert "WHERE ticker = $1 AND date >= $2 AND date <= $3" in valuation._VALUATION_SQL
    assert valuation._VALUATION_SQL.rstrip().endswith("ORDER BY date")
    assert "market_cap, reported_currency\n  FROM market.valuation_snapshots" in valuation._VALUATION_SQL  # the stored one


@pytest.mark.parametrize("ticker", ["ZZZZ", "", None])
def test_ticker_with_no_row_gives_an_empty_list(db, ticker):
    assert asyncio.run(valuation.valuation(ticker)) == []


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        asyncio.run(valuation.valuation("AAPL", date(2026, 12, 2), date(2026, 12, 1)))
    assert db == []


def test_synthetic_valuation_replaces_the_valuation_read_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    from arora_data import _db, fred
    for obj, attr in [(_db, "_pool"), (valuation, "_read"), (forex, "_stored"), (_readers, "_read_prices"),
                      (warnings, "formatwarning")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "market"))
    import _synthetic_valuation  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    _synthetic_valuation.use()
    got = asyncio.run(valuation.valuation("aapl", date(2026, 12, 7), date(2026, 12, 13)))
    assert [r.date for r in got] == [date(2026, 12, d) for d in (7, 8, 9, 10, 11)]  # the weekdays
    assert all(r.ticker == "AAPL" and r.market_cap and r.enterprise_value for r in got)
    assert any(r.trailing_pe is not None and r.trailing_pe < 0 for r in asyncio.run(valuation.valuation("MSFT")))
    assert asyncio.run(valuation.valuation("ZZZZ")) == []
    with pytest.warns(UserWarning, match="have no reported_currency"):
        eur = asyncio.run(valuation.valuation("AAPL", date(2026, 12, 18), date(2026, 12, 24), quote="EUR"))
    assert {r.market_cap is None for r in eur} == {True, False}
    assert all((r.market_cap is None) == (r.reported_currency is None) == (r.quote_date is None) for r in eur)
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(fred.fred("DFF", date(2026, 1, 1)))  # a read it does not replace must not reach prod
