"""Synthetic stand-ins for the FMP price target tables of the estimates schema, so the notebooks of price_targets.py can
be published without the licensed data of FMP.

use() points the read of price_targets.py at made-up rows. Five tickers have rows (SYMBOLS); another ticker has none.
Each ticker has a row for each day of DAYS (2026-06-14 to 2026-12-19) in both tables: a seeded random walk of the
targets near 100, and made-up counts and publishers (PUBLISHERS). A mean is 0 when its count is 0, as in prod. A value
is the same on every call. Nothing here is FMP data, and only the functions' inputs are replaced: their code runs
unchanged.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import random
from decimal import Decimal

from arora_data import _db, price_targets

SYMBOLS = ("AAPL", "BRK-B", "JPM", "MSFT", "XOM")
PUBLISHERS = ("News A", "News B", "News C", "News D")
DAYS = [dt.date(2026, 6, 14) + dt.timedelta(days=i) for i in range(189)]
SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."


def _price(x: float) -> Decimal:
    return Decimal(f"{x:.6f}")


def _rows(sql: str, ticker: str) -> list[dict]:
    rng = random.Random(f"{sql}/{ticker}")  # noqa: S311 - made-up data, not a secret
    level, rows = 100.0, []
    for day in DAYS:
        level *= 1 + rng.gauss(0, 0.01)
        if sql == price_targets._CONSENSUS_SQL:
            rows.append({"ticker": ticker, "date": day, "target_high": _price(level * 1.3),
                         "target_low": _price(level * 0.7), "target_median": _price(level * 1.02),
                         "target_consensus": _price(level)})
            continue
        row = {"ticker": ticker, "date": day, "publishers": json.dumps(rng.sample(PUBLISHERS, rng.randint(1, 4)))}
        for window, most in (("last_month", 3), ("last_quarter", 10), ("last_year", 40), ("all_time", 200)):
            count = rng.randint(0, most)
            row[f"{window}_count"] = count
            row[f"{window}_avg_price_target"] = _price(level * rng.uniform(0.9, 1.1) if count else 0)
        rows.append(row)
    return rows


async def _read(sql: str, ticker: str) -> list[dict]:
    return _rows(sql, ticker) if ticker in SYMBOLS else []


def use() -> None:
    """Point the price target functions at the synthetic data, unless ARORA_REAL_DATA=1, and print which data is in
    use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_price_targets.py doesn't"
                           " replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    price_targets._read = _read
    print(SYNTHETIC)
