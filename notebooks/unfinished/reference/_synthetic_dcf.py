"""Synthetic stand-ins for reference.dcf_valuations (FMP), so the dcf_valuations() notebook can be published without
FMP data.

use() points dcf_valuations() at made-up rows and blocks every other read of the database. The tickers are real
tickers, so the notebook calls are the same with real data. The values are made up from a seeded random generator,
thus they are the same on each run: one row each Saturday from 2026-04-11 to 2026-12-19, and one row of MSFT with no
DCF value, as the real table has for a few rows. Nothing here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os
import random
from decimal import Decimal

from arora_data import _db, dcf

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

_SATURDAYS = [dt.date(2026, 4, 11) + dt.timedelta(weeks=w) for w in range(37)]


def _rows(ticker: str) -> list[dict]:
    rng = random.Random(f"reference.dcf_valuations/{ticker}")  # noqa: S311 - made-up data, not a secret
    price, value = rng.uniform(20, 400), rng.uniform(20, 400)
    rows = []
    for day in _SATURDAYS:
        price *= rng.uniform(0.95, 1.05)
        value *= rng.uniform(0.99, 1.01)
        no_value = ticker == "MSFT" and day == dt.date(2026, 6, 20)
        rows.append({"ticker": ticker, "date": day, "dcf": None if no_value else Decimal(f"{value:.6f}"),
                     "stock_price": Decimal(f"{price:.2f}")})
    return rows


_ROWS = {t: _rows(t) for t in ("AAPL", "MSFT", "BRK-B", "JPM", "XOM")}


async def _read(sql: str, *args: object) -> list[dict]:
    if sql == dcf._KNOWN_SQL:
        return [{"found": args[0] in _ROWS}]
    if sql == dcf._DCF_SQL:
        key, start, end = args
        return [dict(r) for r in _ROWS.get(str(key), []) if start <= r["date"] <= end]  # type: ignore[operator]
    raise RuntimeError("synthetic data has no rows for this query")


def use() -> None:
    """Point dcf_valuations() at the synthetic rows, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_dcf.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    dcf._read = _read
    print(SYNTHETIC)
