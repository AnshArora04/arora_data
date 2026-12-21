"""consensus_estimates() and earnings_surprises(): the ticker check, the read of each table and the synthetic data of
the notebook, with the database faked."""
import asyncio
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, consensus

# The ticker is a prod label. The rows are made up.
SYNTHETIC = Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "estimates"
READ = datetime(2026, 12, 19, 5, 12, tzinfo=UTC)


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if args[0] != "AAPL":
            return []
        if sql == consensus._ESTIMATES_SQL:
            return [{"ticker": "AAPL", "fiscal_year": y, "fiscal_quarter": 0, "estimate_date": date(y, 6, 30),
                     "revenue_estimate": Decimal("1.0E11"), "ebitda_estimate": None, "eps_estimate": Decimal("1.23"),
                     "analyst_count": 9, "ingested_at": READ} for y in (2026, 2027)]
        return [{"ticker": "AAPL", "date": d, "eps_estimated": Decimal("0.50"), "eps_actual": actual,
                 "revenue_estimated": None, "revenue_actual": None}
                for d, actual in ((date(2026, 8, 3), Decimal("0.55")), (date(2027, 2, 1), None))]

    monkeypatch.setattr(consensus, "_read", read)
    return reads


def test_the_estimates_are_one_row_for_each_fiscal_year_in_the_order_of_the_read(db):
    found = asyncio.run(consensus.consensus_estimates(" aapl "))
    assert [(r.fiscal_year, r.estimate_date, r.eps_estimate, r.ingested_at) for r in found] == [
        (2026, date(2026, 6, 30), Decimal("1.23"), READ), (2027, date(2027, 6, 30), Decimal("1.23"), READ)]
    assert db == [(consensus._ESTIMATES_SQL, "AAPL")]


def test_the_surprises_keep_a_future_report_with_no_actual_values(db):
    found = asyncio.run(consensus.earnings_surprises("AAPL"))
    assert [(r.date, r.eps_actual) for r in found] == [(date(2026, 8, 3), Decimal("0.55")), (date(2027, 2, 1), None)]
    assert db == [(consensus._SURPRISES_SQL, "AAPL")]


@pytest.mark.parametrize(("call", "sql", "kind"), [
    (consensus.consensus_estimates, consensus._ESTIMATES_SQL, "consensus estimates"),
    (consensus.earnings_surprises, consensus._SURPRISES_SQL, "earnings surprises")], ids=["estimates", "surprises"])
@pytest.mark.parametrize(("ticker", "key"), [("MSFT", "MSFT"), ("brk.a", "BRK-A"), ("", None), (" ", None), (5, None)])
def test_a_ticker_with_no_rows_raises(db, call, sql, kind, ticker, key):
    with pytest.raises(ValueError, match=f"^{re.escape(repr(ticker))} has no stored {kind}$"):
        asyncio.run(call(ticker))
    assert db == ([(sql, key)] if key else [])


def test_the_estimates_read_keeps_the_newest_read_of_each_fiscal_year():
    assert " ".join(consensus._ESTIMATES_SQL.split()) == (
        "SELECT DISTINCT ON (fiscal_year, fiscal_quarter) ticker, fiscal_year, fiscal_quarter, estimate_date,"
        " revenue_estimate, ebitda_estimate, eps_estimate, analyst_count, ingested_at FROM estimates.consensus_estimates"
        " WHERE ticker = $1 ORDER BY fiscal_year, fiscal_quarter, ingested_at DESC, estimate_date DESC")


def test_the_surprises_read_gives_every_row_of_the_ticker_oldest_first():
    assert " ".join(consensus._SURPRISES_SQL.split()) == (
        "SELECT ticker, date, eps_estimated, eps_actual, revenue_estimated, revenue_actual"
        " FROM estimates.earnings_surprises WHERE ticker = $1 ORDER BY date")


def test_the_synthetic_data_replaces_the_read_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    for obj, attr in [(_db, "_pool"), (consensus, "_read")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(SYNTHETIC))
    import _synthetic_consensus as synthetic  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    synthetic.use()
    estimates = asyncio.run(consensus.consensus_estimates("aapl"))
    surprises = asyncio.run(consensus.earnings_surprises("AAPL"))
    assert [r.fiscal_year for r in estimates] == list(range(2020, 2031))
    assert all(r.eps_estimate and r.analyst_count for r in estimates)
    assert [r.date for r in surprises] == sorted(r.date for r in surprises) and len(surprises) == 24
    assert [r.eps_actual is None for r in surprises] == [False] * 22 + [True] * 2  # the last 2 are future reports
    assert asyncio.run(consensus.consensus_estimates("AAPL")) == estimates  # the same on every call
    assert asyncio.run(consensus.consensus_estimates("MSFT")) != estimates
    with pytest.raises(ValueError, match="^'ZZZZ' has no stored earnings surprises$"):
        asyncio.run(consensus.earnings_surprises("ZZZZ"))
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(_db._pool())
