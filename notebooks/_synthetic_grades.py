"""Synthetic stand-ins for the FMP grade tables of the estimates schema, so the notebooks of grades.py can be published
without the licensed data of FMP.

use() points the read of grades.py at made-up rows. Five tickers have rows (SYMBOLS); another ticker has none. Each
ticker has 60 grades of the firms in FIRMS, one each Friday from 2025-11-07 to 2026-12-25, daily grade counts on DAYS (2026-06-14 to 2026-12-19) and
monthly grade counts on MONTHS (the first day of each month of 2024 to 2026-12). Each value is a seeded random choice,
thus a value is the same on every call. Nothing here is FMP data, and only the functions' inputs are replaced: their
code runs unchanged.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used.
"""
from __future__ import annotations

import datetime as dt
import os
import random

from arora_data import _db, grades

SYMBOLS = ("AAPL", "BRK-B", "JPM", "MSFT", "XOM")
FIRMS = ("Firm A", "Firm B", "Firm C", "Firm D")
GRADES = ("Sell", "Hold", "Buy")
DAYS = [dt.date(2026, 6, 14) + dt.timedelta(days=i) for i in range(189)]
MONTHS = [dt.date(y, m, 1) for y in (2024, 2025, 2026) for m in range(1, 13)]
SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."


def _changes(ticker: str, rng: random.Random) -> list[dict]:
    rows, last = [], dict.fromkeys(FIRMS, "Hold")
    for i in range(60):
        firm, new = rng.choice(FIRMS), rng.choice(GRADES)
        old, last[firm] = last[firm], new
        action = "maintain" if new == old else ("upgrade" if GRADES.index(new) > GRADES.index(old) else "downgrade")
        rows.append({"ticker": ticker, "date": dt.date(2025, 11, 7) + dt.timedelta(weeks=i), "grading_company": firm,
                     "previous_grade": old, "new_grade": new, "action": action})
    return rows


def _counts(ticker: str, rng: random.Random, days: list[dt.date], consensus: bool) -> list[dict]:
    rows = []
    for day in days:
        row = {"ticker": ticker, "date": day, "strong_buy": rng.randint(0, 5), "buy": rng.randint(5, 40),
               "hold": rng.randint(2, 20), "sell": rng.randint(0, 5), "strong_sell": rng.randint(0, 2)}
        if consensus:
            row["consensus"] = "Buy" if row["buy"] > row["hold"] else "Hold"
        rows.append(row)
    return rows


async def _read(sql: str, tickers: list[str], start: dt.date = dt.date.min, end: dt.date = dt.date.max) -> list[dict]:
    held = [t for t in SYMBOLS if t in tickers]
    if "AS stored" in sql:  # grades._KNOWN_SQL: the tickers that the table holds
        return [{"ticker": t} for t in held]
    return [r for t in held for r in _of(sql, t) if start <= r["date"] <= end]


def _of(sql: str, ticker: str) -> list[dict]:
    rng = random.Random(f"{sql}/{ticker}")  # noqa: S311 - made-up data, not a secret
    if sql == grades._GRADES_SQL:
        return _changes(ticker, rng)
    if sql == grades._CONSENSUS_SQL:
        return _counts(ticker, rng, DAYS, consensus=True)
    return _counts(ticker, rng, MONTHS, consensus=False)


def use() -> None:
    """Point the grade functions at the synthetic data, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_grades.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    grades._read = _read
    print(SYNTHETIC)
