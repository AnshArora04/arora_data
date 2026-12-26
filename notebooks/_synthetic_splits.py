"""Synthetic stand-ins for the FMP tables of the market schema, so their notebooks can be published without FMP data.

use() points splits() at made-up splits. Each ticker of TICKERS has a made-up 2:1 split on 2000-03-13, a 4:1 split
on 2020-06-15 and a declared 1:10 reverse split 30 days after today. Nothing here is FMP data, and only the read of
the function is replaced: its code runs unchanged.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used.
"""
from __future__ import annotations

import datetime as dt
import os

from arora_data import _db, splits
from arora_data.dates import today_et

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."
TICKERS = ("AAPL", "BRK-B", "MSFT")


def _splits() -> list[dict]:
    return [{"date": dt.date(2000, 3, 13), "numerator": 2, "denominator": 1},
            {"date": dt.date(2020, 6, 15), "numerator": 4, "denominator": 1},
            {"date": today_et() + dt.timedelta(30), "numerator": 1, "denominator": 10}]


async def _splits_read(sql: str, *args: object) -> list[dict]:
    if sql != splits._SPLITS_SQL:
        raise RuntimeError("synthetic data has no other splits read")
    keys, start, end = args
    return [{"ticker": t, **r} for t in TICKERS if t in keys for r in _splits() if start <= r["date"] <= end]


def use() -> None:
    """Point the market functions at the synthetic data, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_splits.py doesn't replace")

    # Every connection goes through _db._pool, thus a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    splits._read = _splits_read
    print(SYNTHETIC)
