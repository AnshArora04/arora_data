"""Synthetic stand-ins for the FMP consensus tables of the estimates schema, so the notebooks of consensus.py can be
published without the licensed data of FMP.

use() points the read of consensus.py at made-up rows. Five tickers have rows (SYMBOLS); another ticker has none.
Each ticker has the consensus estimates of the fiscal years 2020 to 2030 (one row each, read on 2026-12-19), and 24
quarterly earnings reports from 2021-01-28: the last 2 are future reports with no actual values. Each value is a seeded
random number, thus a value is the same on every call. Nothing here is FMP data, and only the functions' inputs are
replaced: their code runs unchanged.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used.
"""
from __future__ import annotations

import datetime as dt
import os
import random
from decimal import Decimal

from arora_data import _db, consensus

SYMBOLS = ("AAPL", "BRK-B", "JPM", "MSFT", "XOM")
SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."
READ = dt.datetime(2026, 12, 19, 5, 12, tzinfo=dt.UTC)
REPORTS = [dt.date(2021, 1, 28) + dt.timedelta(days=91 * i) for i in range(24)]


def _estimates(ticker: str, rng: random.Random) -> list[dict]:
    revenue, eps = rng.uniform(5e10, 4e11), rng.uniform(1, 10)
    return [{"ticker": ticker, "fiscal_year": y, "fiscal_quarter": 0, "estimate_date": dt.date(y, 12, 31),
             "revenue_estimate": Decimal(f"{revenue * 1.06 ** (y - 2020):.2f}"),
             "ebitda_estimate": Decimal(f"{revenue * 0.3 * 1.06 ** (y - 2020):.2f}"),
             "eps_estimate": Decimal(f"{eps * 1.08 ** (y - 2020):.4f}"), "analyst_count": rng.randint(5, 40),
             "ingested_at": READ} for y in range(2020, 2031)]


def _surprises(ticker: str, rng: random.Random) -> list[dict]:
    rows = []
    for i, day in enumerate(REPORTS):
        eps, revenue = rng.uniform(0.5, 3) * 1.02 ** i, rng.uniform(2e10, 1e11) * 1.015 ** i
        future = i >= len(REPORTS) - 2
        rows.append({"ticker": ticker, "date": day, "eps_estimated": Decimal(f"{eps:.4f}"),
                     "eps_actual": None if future else Decimal(f"{eps * rng.uniform(0.9, 1.15):.4f}"),
                     "revenue_estimated": Decimal(f"{revenue:.2f}"),
                     "revenue_actual": None if future else Decimal(f"{revenue * rng.uniform(0.95, 1.05):.2f}")})
    return rows


async def _read(sql: str, ticker: str) -> list[dict]:
    if ticker not in SYMBOLS:
        return []
    rng = random.Random(f"{sql == consensus._ESTIMATES_SQL}/{ticker}")  # noqa: S311 - made-up data, not a secret
    return _estimates(ticker, rng) if sql == consensus._ESTIMATES_SQL else _surprises(ticker, rng)


def use() -> None:
    """Point consensus_estimates() and earnings_surprises() at the synthetic data, unless ARORA_REAL_DATA=1, and print
    which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_consensus.py doesn't"
                           " replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    consensus._read = _read
    print(SYNTHETIC)
