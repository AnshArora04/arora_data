"""splits(): the SQL and its arguments, the ticker key, the open range, the row mapping and the ticker with no row,
with the database faked."""
import asyncio
from datetime import date
from pathlib import Path

import pytest

from arora_data import splits
from arora_data.dates import today_et

# Made-up rows in the shape of the table: a forward split and a reverse split.
ROWS = [{"date": date(2014, 6, 9), "numerator": 7, "denominator": 1},
        {"date": date(2020, 8, 31), "numerator": 1, "denominator": 30}]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        assert sql == splits._SPLITS_SQL
        return [dict(r) for r in ROWS] if args[0] == "AAPL" else []

    monkeypatch.setattr(splits, "_read", read)
    return reads


def test_splits_gives_the_stored_rows_with_the_ticker_and_no_limit_by_default(db):
    got = asyncio.run(splits.splits(" aapl "))
    assert [s.model_dump() for s in got] == [{"ticker": "AAPL", **r} for r in ROWS]
    assert db == [(splits._SPLITS_SQL, "AAPL", date.min, date.max)]


def test_splits_range_and_ticker_key(db):
    asyncio.run(splits.splits("brk.b", date(2020, 1, 1), date(2020, 12, 31)))
    asyncio.run(splits.splits("AAPL", end=date(2020, 12, 31)))
    asyncio.run(splits.splits("AAPL", date(2020, 1, 1)))
    assert db == [(splits._SPLITS_SQL, "BRK-B", date(2020, 1, 1), date(2020, 12, 31)),
                  (splits._SPLITS_SQL, "AAPL", date.min, date(2020, 12, 31)),
                  (splits._SPLITS_SQL, "AAPL", date(2020, 1, 1), date.max)]


def test_splits_sql_reads_one_ticker_in_the_range_oldest_first():
    assert "WHERE ticker = $1 AND date >= $2 AND date <= $3" in splits._SPLITS_SQL
    assert splits._SPLITS_SQL.rstrip().endswith("ORDER BY date")


@pytest.mark.parametrize("ticker", ["ZZZZ", "", None])
def test_ticker_with_no_row_gives_an_empty_list(db, ticker):
    assert asyncio.run(splits.splits(ticker)) == []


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
    assert [(s.date, s.numerator, s.denominator) for s in got[:2]] == [(date(2000, 6, 21), 2, 1), (date(2020, 8, 31), 4, 1)]
    assert got[-1].date > today_et() and got[-1].numerator < got[-1].denominator  # a declared reverse split
    assert asyncio.run(splits.splits("AAPL", date(2001, 1, 1), date(2019, 12, 31))) == []
    assert asyncio.run(splits.splits("ZZZZ")) == []
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(fred.fred("DFF", date(2026, 1, 1)))  # a read it does not replace must not reach prod
