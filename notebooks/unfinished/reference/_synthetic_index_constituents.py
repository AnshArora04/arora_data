"""Synthetic stand-ins for reference.index_constituents (FMP), so the index_constituents() notebook can be published without FMP data.

use() points index_constituents() at made-up rows and blocks every other read of the database. The index names and the tickers are real, so the notebook calls are the same with real
data. The membership periods, the reasons and the other values are made up from a seeded random generator, thus they
are the same on each run. Nothing here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os
import random

from arora_data import _db, index_constituents

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

_rng = random.Random("reference.index_constituents")  # noqa: S311 - made-up data, not a secret

_TICKERS = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "JPM", "XOM", "KO", "PG", "INTC", "WBA", "GE", "IBM"]
_SIZE = {"dowjones": 8, "nasdaq": 10, "sp500": 12}
_REMOVED, _BACK = 0.3, 0.5  # the share of tickers with a removal, and of those with a second period


def _periods(index_name: str) -> list[dict]:
    rows = []
    for ticker in _TICKERS[:_SIZE[index_name]]:
        start = dt.date(_rng.randint(1985, 2005), _rng.randint(1, 12), 1)
        removed = _rng.random() < _REMOVED
        end = dt.date(_rng.randint(2011, 2024), _rng.randint(1, 12), 1) if removed else None
        rows.append({"index_name": index_name, "ticker": ticker, "security_name": f"Synthetic {ticker} Inc.",
                     "effective_date": start, "removal_date": end, "sector": None if removed else "Technology",
                     "sub_sector": None if removed else "Software", "headquarters": None if removed else "Springfield",
                     "cik": None if removed else f"{9_000_000 + len(rows):010d}", "founded": None if removed else "1970",
                     "reason": "Market capitalization change." if removed else None})
        if end and _rng.random() < _BACK:  # a second period after the removal
            rows.append({**rows[-1], "effective_date": end + dt.timedelta(days=_rng.randint(100, 900)), "removal_date": None,
                         "sector": "Technology", "sub_sector": "Software", "headquarters": "Springfield",
                         "cik": f"{9_000_000 + len(rows):010d}", "founded": "1970", "reason": None})
    return rows


_ROWS = [r for name in _SIZE for r in _periods(name)]


async def _read(sql: str, *args: object) -> list[dict]:
    if sql == index_constituents._NAMES_SQL:
        return [{"index_name": name} for name in sorted(_SIZE)]
    if sql == index_constituents._MEMBERS_SQL:
        name, on = args
        if not isinstance(on, dt.date):
            raise TypeError("the date must be a date")
        rows = [r for r in _ROWS if r["index_name"] == name and r["effective_date"] <= on
                and (r["removal_date"] is None or r["removal_date"] > on)]
        return [dict(r) for r in sorted(rows, key=lambda r: (r["ticker"], r["effective_date"]))]
    raise RuntimeError("synthetic data has no rows for this query")


def use() -> None:
    """Point index_constituents() at the synthetic rows, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_index_constituents.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    index_constituents._read = _read
    print(SYNTHETIC)
