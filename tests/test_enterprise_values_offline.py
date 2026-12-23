"""enterprise_values(): the SQL and its arguments, the ticker key, the open range, the row mapping and the ticker with
no row, with the database faked."""
import asyncio
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _readers, enterprise_values as ev, forex

# Made-up rows in the shape of the table: a positive and a negative enterprise value.
ROWS = [
    {"date": date(2016, 6, 25), "stock_price": Decimal("25.00"), "number_of_shares": 1000, "market_capitalization":
     Decimal("25000.00"), "minus_cash": Decimal("3000.00"), "add_total_debt": Decimal("1000.00"),
     "enterprise_value": Decimal("23000.00")},
    {"date": date(2017, 6, 24), "stock_price": Decimal("1.00"), "number_of_shares": 1000, "market_capitalization":
     Decimal("1000.00"), "minus_cash": Decimal("5000.00"), "add_total_debt": Decimal("0.00"),
     "enterprise_value": Decimal("-4000.00")},
]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        assert sql == ev._ENTERPRISE_VALUES_SQL
        return [dict(r) for r in ROWS] if args[0] == "AAPL" else []

    monkeypatch.setattr(ev, "_read", read)
    return reads


def test_enterprise_values_gives_the_stored_rows_with_the_ticker_and_no_limit_by_default(db):
    got = asyncio.run(ev.enterprise_values(" aapl "))
    assert [r.model_dump() for r in got] == [{"ticker": "AAPL", **r, "quote": None, "quote_date": None} for r in ROWS]
    assert db == [(ev._ENTERPRISE_VALUES_SQL, "AAPL", date.min, date.max)]


def test_enterprise_values_range_and_ticker_key(db):
    asyncio.run(ev.enterprise_values("brk.b", date(2020, 1, 1), date(2020, 12, 31)))
    asyncio.run(ev.enterprise_values("AAPL", end=date(2020, 12, 31)))
    asyncio.run(ev.enterprise_values("AAPL", date(2020, 1, 1)))
    assert db == [(ev._ENTERPRISE_VALUES_SQL, "BRK-B", date(2020, 1, 1), date(2020, 12, 31)),
                  (ev._ENTERPRISE_VALUES_SQL, "AAPL", date.min, date(2020, 12, 31)),
                  (ev._ENTERPRISE_VALUES_SQL, "AAPL", date(2020, 1, 1), date.max)]


def test_enterprise_values_sql_reads_the_annual_rows_of_one_ticker_in_the_range_oldest_first():
    assert "WHERE ticker = $1 AND period = 'annual' AND date >= $2 AND date <= $3" in ev._ENTERPRISE_VALUES_SQL
    assert "WHERE e.ticker = $1 AND e.period = 'annual' AND e.date >= $2 AND e.date <= $3" in ev._CURRENCY_SQL
    assert "WHERE k.ticker = e.ticker AND k.period = 'annual' AND k.date = e.date" in ev._CURRENCY_SQL
    assert ev._ENTERPRISE_VALUES_SQL.rstrip().endswith("ORDER BY date")


@pytest.mark.parametrize("ticker", ["ZZZZ", "", None])
def test_ticker_with_no_row_gives_an_empty_list(db, ticker):
    assert asyncio.run(ev.enterprise_values(ticker)) == []


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        asyncio.run(ev.enterprise_values("AAPL", date(2021, 1, 1), date(2020, 1, 1)))
    assert db == []


def test_synthetic_enterprise_values_replaces_the_enterprise_values_read_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    from arora_data import _db, fred
    for obj, attr in [(_db, "_pool"), (ev, "_read"), (forex, "_stored"), (_readers, "_read_prices")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "market"))
    import _synthetic_enterprise_values  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    _synthetic_enterprise_values.use()
    got = asyncio.run(ev.enterprise_values("aapl"))
    assert [r.date for r in got] == [date(y, 9, 30) for y in range(2016, 2026)]
    for d in (r.model_dump() for r in got):
        assert d["market_capitalization"] == d["stock_price"] * d["number_of_shares"]
        assert d["enterprise_value"] == d["market_capitalization"] - d["minus_cash"] + d["add_total_debt"]
    assert asyncio.run(ev.enterprise_values("AAPL", date(2020, 1, 1), date(2020, 12, 31)))[0].date == date(2020, 9, 30)
    assert asyncio.run(ev.enterprise_values("ZZZZ")) == []
    eur = asyncio.run(ev.enterprise_values("AAPL", quote="EUR"))
    assert all(r.quote_date and r.stock_price not in (None, s.stock_price) for r, s in zip(eur, got, strict=True))
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(fred.fred("DFF", date(2026, 1, 1)))  # a read it does not replace must not reach prod
