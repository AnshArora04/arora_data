"""splits(): the SQL and its arguments, the ticker key, the open range, the row mapping and the ticker with no row,
with the database faked."""
import asyncio
import warnings
from datetime import date
from pathlib import Path

import polars as pl
import pytest

from arora_data import splits
from arora_data.dates import today_et

# Made-up rows in the shape of the table: a forward split and a reverse split.
ROWS = [{"date": date(2015, 3, 2), "numerator": 7, "denominator": 1},
        {"date": date(2020, 6, 15), "numerator": 1, "denominator": 30}]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        assert sql == splits._SPLITS_SQL
        return [{"ticker": t, **r} for t in ("AAPL", "MSFT") if t in args[0] for r in ROWS]

    monkeypatch.setattr(splits, "_read", read)
    return reads


def test_splits_gives_the_stored_rows_with_the_ticker_and_no_limit_by_default(db):
    got = asyncio.run(splits.splits(" aapl "))
    assert [s.model_dump() for s in got] == [{"ticker": "AAPL", **r} for r in ROWS]
    assert db == [(splits._SPLITS_SQL, ["AAPL"], date.min, date.max)]


def test_splits_range_and_ticker_key(db):
    asyncio.run(splits.splits("brk.b", date(2020, 1, 1), date(2020, 12, 31)))
    asyncio.run(splits.splits("AAPL", end=date(2020, 12, 31)))
    asyncio.run(splits.splits("AAPL", date(2020, 1, 1)))
    assert db == [(splits._SPLITS_SQL, ["BRK-B"], date(2020, 1, 1), date(2020, 12, 31)),
                  (splits._SPLITS_SQL, ["AAPL"], date.min, date(2020, 12, 31)),
                  (splits._SPLITS_SQL, ["AAPL"], date(2020, 1, 1), date.max)]


def test_splits_sql_reads_the_tickers_in_the_range_oldest_first():
    assert "WHERE ticker = ANY($1) AND date >= $2 AND date <= $3" in splits._SPLITS_SQL
    assert splits._SPLITS_SQL.rstrip().endswith("ORDER BY ticker, date")


def test_a_list_gives_one_flat_list_with_one_read_and_no_warning_for_a_ticker_with_no_split(db):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        got = asyncio.run(splits.splits(["msft", "ZZZZ", " aapl "], date(2015, 1, 1), date(2020, 12, 31)))
    assert [(s.ticker, s.date) for s in got] == [(t, r["date"]) for t in ("AAPL", "MSFT") for r in ROWS]
    assert db == [(splits._SPLITS_SQL, ["MSFT", "ZZZZ", "AAPL"], date(2015, 1, 1), date(2020, 12, 31))]


@pytest.mark.parametrize("ticker", ["ZZZZ", "", None])
def test_ticker_with_no_row_gives_an_empty_list(db, ticker):
    assert asyncio.run(splits.splits(ticker)) == []


@pytest.mark.parametrize("ticker", [("AAPL",), {"AAPL"}, pl.Series(["AAPL"])], ids=["tuple", "set", "column"])
def test_another_collection_than_a_list_raises_before_any_read(db, ticker):
    with pytest.raises(TypeError, match=f"^ticker must be a str or a list, not {type(ticker).__name__}$"):
        asyncio.run(splits.splits(ticker))
    assert db == []


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        asyncio.run(splits.splits("AAPL", date(2021, 1, 1), date(2020, 1, 1)))
    assert db == []


def test_synthetic_splits_replaces_the_splits_read_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    from arora_data import _db, fred
    for obj, attr in [(_db, "_pool"), (splits, "_read")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "market"))
    import _synthetic_splits  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    _synthetic_splits.use()
    got = asyncio.run(splits.splits("aapl"))
    assert [(s.date, s.numerator, s.denominator) for s in got[:2]] == [(date(2000, 3, 13), 2, 1), (date(2020, 6, 15), 4, 1)]
    assert got[-1].date > today_et() and got[-1].numerator < got[-1].denominator  # a declared reverse split
    assert asyncio.run(splits.splits("AAPL", date(2001, 1, 1), date(2019, 12, 31))) == []
    assert asyncio.run(splits.splits("ZZZZ")) == []
    assert {s.ticker for s in asyncio.run(splits.splits(["MSFT", "ZZZZ", "AAPL"]))} == {"AAPL", "MSFT"}
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(fred.fred("DFF", date(2026, 1, 1)))  # a read it does not replace must not reach prod
