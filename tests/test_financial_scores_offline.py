"""financial_scores(): the ticker key, the date range and its defaults, the unknown ticker, the empty range and the SQL
that it sends, with the database faked. The rows are made up: FMP data is not published."""
import asyncio
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, financial_scores, usa_industry

D = dt.date
FIELDS = ["ticker", "date", "altman_z_score", "piotroski_score", "working_capital", "total_assets",
          "retained_earnings", "ebit", "market_cap", "total_liabilities", "revenue", "reported_currency"]
ROWS = [{"ticker": "ZZ-B", "date": D(2026, 12, d), "altman_z_score": Decimal("3.1") if d != 12 else None,
         "piotroski_score": 7, "working_capital": Decimal(10), "total_assets": Decimal(100),
         "retained_earnings": Decimal(-5), "ebit": Decimal(8), "market_cap": Decimal(500),
         "total_liabilities": Decimal(60), "revenue": Decimal(90),
         "reported_currency": "TWD" if d == 19 else None} for d in (5, 12, 19)]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if sql == financial_scores._KNOWN_SQL:
            return [{"found": args[0] == "ZZ-B"}]
        assert sql == financial_scores._SCORES_SQL
        return [dict(r) for r in ROWS if r["ticker"] == args[0] and args[1] <= r["date"] <= args[2]]

    monkeypatch.setattr(financial_scores, "_read", read)
    monkeypatch.setattr(financial_scores, "today_et", lambda: D(2026, 12, 19))
    return reads


def test_range(db):
    got = asyncio.run(financial_scores.financial_scores("ZZ-B", D(2026, 12, 6), D(2026, 12, 19)))
    assert [r.model_dump() for r in got] == ROWS[1:]
    assert db == [(financial_scores._SCORES_SQL, "ZZ-B", D(2026, 12, 6), D(2026, 12, 19))]


def test_defaults_are_the_first_row_and_today_et(db):
    assert len(asyncio.run(financial_scores.financial_scores(" zz.b "))) == 3
    assert db == [(financial_scores._SCORES_SQL, "ZZ-B", D.min, D(2026, 12, 19))]


def test_empty_range_of_a_known_ticker_is_an_empty_list(db):
    assert asyncio.run(financial_scores.financial_scores("ZZ-B", D(2027, 1, 1), D(2027, 2, 1))) == []
    assert db[-1] == (financial_scores._KNOWN_SQL, "ZZ-B")


def test_unknown_ticker_raises(db):
    with pytest.raises(ValueError, match=r"^'nope' is not a ticker of reference.financial_scores$"):
        asyncio.run(financial_scores.financial_scores("nope"))
    assert [sql for sql, *_ in db] == [financial_scores._SCORES_SQL, financial_scores._KNOWN_SQL]


@pytest.mark.parametrize("ticker", ["", "  ", None, 5])
def test_blank_ticker_raises_with_no_read(db, ticker):
    with pytest.raises(ValueError, match=r"is not a ticker of reference.financial_scores$"):
        asyncio.run(financial_scores.financial_scores(ticker))
    assert db == []


def test_start_after_end_raises(db):
    with pytest.raises(ValueError, match="^start must be on or before end$"):
        asyncio.run(financial_scores.financial_scores("ZZ-B", D(2026, 12, 2), D(2026, 12, 1)))
    assert db == []


def test_sql_reads_the_index_and_selects_each_field_of_the_row():
    select, rest = financial_scores._SCORES_SQL.split("  FROM ")
    assert rest == "reference.financial_scores\n WHERE ticker = $1 AND date >= $2 AND date <= $3\n ORDER BY date\n"
    assert [c.strip() for c in select.removeprefix("\nSELECT ").split(",")] == FIELDS
    assert list(financial_scores.FinancialScores.model_fields) == FIELDS
    assert financial_scores._KNOWN_SQL == (
        "SELECT EXISTS (SELECT 1 FROM reference.financial_scores WHERE ticker = $1) AS found")


def test_synthetic_mode_serves_made_up_rows_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(financial_scores, "_read", financial_scores._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "reference"))
    import _synthetic_financial_scores  # pyright: ignore[reportMissingImports] - on sys.path only at run time

    _synthetic_financial_scores.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(financial_scores.financial_scores("aapl", D(2026, 7, 1), D(2026, 7, 31)))
    assert got and all(r.ticker == "AAPL" and D(2026, 7, 1) <= r.date <= D(2026, 7, 31) for r in got)
    assert [r.date for r in got] == sorted(r.date for r in got)
    assert {r.piotroski_score for r in got} <= set(range(10))
    with pytest.raises(ValueError, match="is not a ticker"):
        asyncio.run(financial_scores.financial_scores("NOT-A-TICKER"))
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
