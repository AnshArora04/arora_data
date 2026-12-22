"""dividends(): the SQL and its arguments, the ticker key, the open range, the row mapping and the ticker with no row,
with the database faked."""
import asyncio
import warnings
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _readers, dividends, forex
from arora_data.dates import today_et

# Made-up rows in the shape of the table: one before a 4:1 split, one declared with no dates yet.
ROWS = [
    {"ex_date": date(2020, 5, 11), "record_date": date(2020, 5, 12), "payment_date": date(2020, 5, 14),
     "declaration_date": date(2020, 4, 30), "dividend": Decimal("0.80"), "adj_dividend": Decimal("0.20"),
     "yield_pct": Decimal("0.70"), "frequency": "Quarterly"},
    {"ex_date": date(2027, 2, 9), "record_date": None, "payment_date": None, "declaration_date": None,
     "dividend": Decimal("0.30"), "adj_dividend": None, "yield_pct": None, "frequency": None},
]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        assert sql == dividends._DIVIDENDS_SQL
        return [dict(r) for r in ROWS] if args[0] == "AAPL" else []

    monkeypatch.setattr(dividends, "_read", read)
    return reads


def test_dividends_gives_the_stored_rows_with_the_ticker_and_no_limit_by_default(db):
    got = asyncio.run(dividends.dividends(" aapl "))
    assert [d.model_dump() for d in got] == [{"ticker": "AAPL", **r, "quote": None, "quote_date": None} for r in ROWS]
    assert db == [(dividends._DIVIDENDS_SQL, "AAPL", date.min, date.max)]


def test_dividends_range_and_ticker_key(db):
    asyncio.run(dividends.dividends("brk.b", date(2020, 1, 1), date(2020, 12, 31)))
    asyncio.run(dividends.dividends("AAPL", end=date(2020, 12, 31)))
    asyncio.run(dividends.dividends("AAPL", date(2020, 1, 1)))
    assert db == [(dividends._DIVIDENDS_SQL, "BRK-B", date(2020, 1, 1), date(2020, 12, 31)),
                  (dividends._DIVIDENDS_SQL, "AAPL", date.min, date(2020, 12, 31)),
                  (dividends._DIVIDENDS_SQL, "AAPL", date(2020, 1, 1), date.max)]


def test_dividends_sql_reads_one_ticker_in_the_range_oldest_first():
    assert "WHERE ticker = $1 AND ex_date >= $2 AND ex_date <= $3" in dividends._DIVIDENDS_SQL
    assert dividends._DIVIDENDS_SQL.rstrip().endswith("ORDER BY ex_date")


@pytest.mark.parametrize("ticker", ["ZZZZ", "", None])
def test_ticker_with_no_row_gives_an_empty_list(db, ticker):
    assert asyncio.run(dividends.dividends(ticker)) == []


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        asyncio.run(dividends.dividends("AAPL", date(2021, 1, 1), date(2020, 1, 1)))
    assert db == []


def test_synthetic_market_replaces_the_dividends_read_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    from arora_data import _db, fred
    for obj, attr in [(_db, "_pool"), (dividends, "_read"), (forex, "_stored"), (_readers, "_read_prices"),
                      (warnings, "formatwarning")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "market"))
    import _synthetic_market  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    _synthetic_market.use()
    got = asyncio.run(dividends.dividends("aapl", date(2020, 1, 1), date(2020, 12, 31)))
    assert [(d.ex_date.month, d.dividend / d.adj_dividend) for d in got if d.dividend and d.adj_dividend] == [(2, 4), (5, 4), (8, 1), (11, 1)]
    assert asyncio.run(dividends.dividends("AAPL"))[-1].ex_date > today_et()  # a declared dividend
    assert asyncio.run(dividends.dividends("ZZZZ")) == []
    with pytest.warns(UserWarning, match="^1 dividends of AAPL have no known currency"):  # the declared dividend
        eur = asyncio.run(dividends.dividends("AAPL", date(2020, 1, 1), quote="EUR"))
    assert [r.dividend is None for r in eur] == [r.ex_date >= today_et() for r in eur]
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(fred.fred("DFF", date(2026, 1, 1)))  # a read it does not replace must not reach prod
