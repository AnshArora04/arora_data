"""financial_ratings(): the ticker check, the read and the synthetic data of the notebook, with the database faked."""
import asyncio
import re
from datetime import date
from pathlib import Path

import pytest

from arora_data import _db, ratings

# The ticker is a prod label. The ratings are made up.
SYNTHETIC = Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "estimates"


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if args[0] != "AAPL":
            return []
        return [{**dict.fromkeys(ratings.FinancialRating.model_fields), "ticker": "AAPL", "date": on, "rating": letter,
                 "overall_score": score} for on, letter, score in ((date(2026, 3, 2), "B", 3), (date(2026, 3, 3), "A", 4))]

    monkeypatch.setattr(ratings, "_read", read)
    return reads


def test_a_ticker_gives_its_ratings_in_the_order_of_the_read(db):
    found = asyncio.run(ratings.financial_ratings(" aapl "))
    assert [(r.date, r.rating, r.overall_score, r.pb_score) for r in found] == [
        (date(2026, 3, 2), "B", 3, None), (date(2026, 3, 3), "A", 4, None)]
    assert db == [(ratings._SQL, "AAPL")]


@pytest.mark.parametrize(("ticker", "key"), [("MSFT", "MSFT"), ("brk.a", "BRK-A"), ("", None), (" ", None), (5, None)])
def test_a_ticker_with_no_rows_raises(db, ticker, key):
    with pytest.raises(ValueError, match=f"^{re.escape(repr(ticker))} has no stored financial ratings$"):
        asyncio.run(ratings.financial_ratings(ticker))
    assert db == ([(ratings._SQL, key)] if key else [])


def test_the_read_gives_every_rating_of_the_ticker_oldest_first():
    assert " ".join(ratings._SQL.split()) == (
        "SELECT ticker, date, rating, overall_score, dcf_score, roe_score, roa_score, debt_to_equity_score, pe_score,"
        " pb_score FROM estimates.financial_ratings WHERE ticker = $1 ORDER BY date")


def test_the_synthetic_data_replaces_the_read_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    for obj, attr in [(_db, "_pool"), (ratings, "_read")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(SYNTHETIC))
    import _synthetic_ratings as synthetic  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    synthetic.use()
    found = asyncio.run(ratings.financial_ratings("aapl"))
    assert [r.date for r in found] == synthetic.DAYS and all(d.weekday() < 5 for d in synthetic.DAYS)
    assert {r.rating for r in found} <= set(synthetic.LETTERS)
    assert all(1 <= s <= 5 for r in found for s in r.model_dump().values() if isinstance(s, int))
    assert asyncio.run(ratings.financial_ratings("AAPL")) == found  # the same on every call
    assert asyncio.run(ratings.financial_ratings("MSFT")) != found
    with pytest.raises(ValueError, match="^'ZZZZ' has no stored financial ratings$"):
        asyncio.run(ratings.financial_ratings("ZZZZ"))
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(_db._pool())
