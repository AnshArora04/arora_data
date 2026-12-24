"""share_float(): the ticker key, the date range and its defaults, the unknown ticker, the empty range and the SQL that
it sends, with the database faked. The rows are made up: FMP data is not published."""
import asyncio
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, usa_industry, share_float

D = dt.date
ROWS = [{"ticker": "ZZ-B", "date": D(2026, 12, d), "free_float_pct": Decimal("85.5"), "float_shares": Decimal(1000),
         "outstanding_shares": Decimal(1200)} for d in (4, 11, 18)]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if sql == share_float._KNOWN_SQL:
            return [{"found": args[0] == "ZZ-B"}]
        assert sql == share_float._FLOAT_SQL
        return [dict(r) for r in ROWS if r["ticker"] == args[0] and args[1] <= r["date"] <= args[2]]

    monkeypatch.setattr(share_float, "_read", read)
    monkeypatch.setattr(share_float, "today_et", lambda: D(2026, 12, 19))
    return reads


def test_range(db):
    got = asyncio.run(share_float.share_float("ZZ-B", D(2026, 12, 5), D(2026, 12, 18)))
    assert [r.model_dump() for r in got] == ROWS[1:]
    assert db == [(share_float._FLOAT_SQL, "ZZ-B", D(2026, 12, 5), D(2026, 12, 18))]


def test_defaults_are_the_first_row_and_today_et(db):
    assert len(asyncio.run(share_float.share_float(" zz.b "))) == 3
    assert db == [(share_float._FLOAT_SQL, "ZZ-B", D.min, D(2026, 12, 19))]


def test_empty_range_of_a_known_ticker_is_an_empty_list(db):
    assert asyncio.run(share_float.share_float("ZZ-B", D(2027, 1, 1), D(2027, 2, 1))) == []
    assert db[-1] == (share_float._KNOWN_SQL, "ZZ-B")


def test_unknown_ticker_raises(db):
    with pytest.raises(ValueError, match=r"^'nope' is not a ticker of reference.share_float$"):
        asyncio.run(share_float.share_float("nope"))
    assert [sql for sql, *_ in db] == [share_float._FLOAT_SQL, share_float._KNOWN_SQL]


@pytest.mark.parametrize("ticker", ["", "  ", None, 5])
def test_blank_ticker_raises_with_no_read(db, ticker):
    with pytest.raises(ValueError, match=r"is not a ticker of reference.share_float$"):
        asyncio.run(share_float.share_float(ticker))
    assert db == []


def test_start_after_end_raises(db):
    with pytest.raises(ValueError, match="^start must be on or before end$"):
        asyncio.run(share_float.share_float("ZZ-B", D(2026, 12, 2), D(2026, 12, 1)))
    assert db == []


def test_sql_reads_the_index_and_selects_each_field_of_the_row():
    select, rest = share_float._FLOAT_SQL.split("  FROM ")
    assert rest == "reference.share_float\n WHERE symbol = $1 AND date >= $2 AND date <= $3\n ORDER BY date\n"
    assert select == "\nSELECT symbol AS ticker, date, free_float_pct, float_shares, outstanding_shares\n"
    assert list(share_float.ShareFloat.model_fields) == ["ticker", "date", "free_float_pct", "float_shares",
                                                         "outstanding_shares"]
    assert share_float._KNOWN_SQL == "SELECT EXISTS (SELECT 1 FROM reference.share_float WHERE symbol = $1) AS found"


def test_synthetic_mode_serves_made_up_rows_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(share_float, "_read", share_float._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "reference"))
    import _synthetic_share_float  # pyright: ignore[reportMissingImports] - on sys.path only at run time

    _synthetic_share_float.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(share_float.share_float("aapl", D(2026, 7, 1), D(2026, 7, 31)))
    assert got and all(r.ticker == "AAPL" and D(2026, 7, 1) <= r.date <= D(2026, 7, 31) for r in got)
    assert [r.date for r in got] == sorted(r.date for r in got)
    with pytest.raises(ValueError, match="is not a ticker"):
        asyncio.run(share_float.share_float("NOT-A-TICKER"))
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
