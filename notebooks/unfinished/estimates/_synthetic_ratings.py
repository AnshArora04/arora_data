"""Synthetic stand-ins for the FMP financial ratings table of the estimates schema, so the notebook of
financial_ratings() can be published without the licensed data of FMP.

use() points the read of ratings.py at made-up rows. Five tickers have rows (SYMBOLS); another ticker has none. Each
ticker has a rating for each weekday of DAYS (2026-01-05 to 2026-12-18): 7 seeded random scores from 1 to 5 that
change on some days, and a letter (LETTERS) from the overall score. A value is the same on every call. Nothing here is
FMP data, and only the function's inputs are replaced: its code runs unchanged.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used.
"""
from __future__ import annotations

import datetime as dt
import os
import random

from arora_data import _db, ratings

SYMBOLS = ("AAPL", "BRK-B", "JPM", "MSFT", "XOM")
LETTERS = ("D+", "C", "B", "A-", "S")  # the letter for an overall score of 1 to 5
SCORES = ("overall_score", "dcf_score", "roe_score", "roa_score", "debt_to_equity_score", "pe_score", "pb_score")
SATURDAY = 5
CHANGE = 0.05  # the chance that one score changes on a day
DAYS = [d for d in (dt.date(2026, 1, 5) + dt.timedelta(days=i) for i in range(348)) if d.weekday() < SATURDAY]
SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."


def _rows(ticker: str) -> list[dict]:
    rng = random.Random(f"ratings/{ticker}")  # noqa: S311 - made-up data, not a secret
    scores, rows = {s: rng.randint(1, 5) for s in SCORES}, []
    for day in DAYS:
        if rng.random() < CHANGE:
            scores[rng.choice(SCORES)] = rng.randint(1, 5)
        rows.append({"ticker": ticker, "date": day, "rating": LETTERS[scores["overall_score"] - 1], **scores})
    return rows


async def _read(sql: str, ticker: str) -> list[dict]:
    return _rows(ticker) if ticker in SYMBOLS else []


def use() -> None:
    """Point financial_ratings() at the synthetic data, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_ratings.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    ratings._read = _read
    print(SYNTHETIC)
