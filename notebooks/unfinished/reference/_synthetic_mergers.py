"""Synthetic stand-ins for reference.mergers_acquisitions (FMP), so the usa_mergers_acquisitions() notebook can be published without FMP data.

use() points usa_mergers_acquisitions() at made-up rows and blocks every other read of the database. The acquirer tickers are real tickers, so the notebook calls are the same with real data.
The targets, dates, links and names are made up from a seeded random generator, thus they are the same on each run. Nothing here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os
import random

from arora_data import _db, mergers

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

_rng = random.Random("reference.mergers_acquisitions")  # noqa: S311 - made-up data, not a secret

_ACQUIRERS = ["MSFT", "AAPL", "JPM", "XOM", "PFE", "CSCO"]
_LISTED = 0.4  # the share of targets with a CIK
_TIMES_FROM = 2001  # the first year with an acceptance time that is not 00:00


def _filing(n: int) -> dict:
    symbol = _rng.choice(_ACQUIRERS)
    day = dt.date(1995, 1, 2) + dt.timedelta(days=_rng.randint(0, 11_300))
    listed = _rng.random() < _LISTED
    target = _rng.choice([a for a in _ACQUIRERS if a != symbol]) if listed and n % 7 == 0 else None
    return {"symbol": symbol, "company_name": f"SYNTHETIC {symbol} CORP", "cik": f"{9_000_000 + _ACQUIRERS.index(symbol):010d}",
            "targeted_company_name": f"Synthetic Target {n}", "targeted_symbol": target,
            "targeted_cik": f"{8_000_000 + n:010d}" if listed else None, "transaction_date": day,
            "accepted_date": dt.datetime.combine(day, dt.time(0, 0) if day.year < _TIMES_FROM else dt.time(16, _rng.randint(0, 59))),
            "link": f"https://example.com/filing/{n}"}


_ROWS = sorted((_filing(n) for n in range(60)),
               key=lambda r: (r["transaction_date"], r["accepted_date"], r["symbol"], r["targeted_company_name"]))


async def _read(sql: str, *args: object) -> list[dict]:
    start, end, *ticker = args
    if not (isinstance(start, dt.date) and isinstance(end, dt.date)):
        raise TypeError("start and end must be dates")
    rows = [r for r in _ROWS if start <= r["transaction_date"] <= end]
    if sql == mergers._ALL_SQL:
        return [dict(r) for r in rows]
    if sql == mergers._TICKER_SQL:
        return [dict(r) for r in rows if ticker[0] in (r["symbol"], r["targeted_symbol"])]
    raise RuntimeError("synthetic data has no rows for this query")


def use() -> None:
    """Point usa_mergers_acquisitions() at the synthetic rows, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_mergers.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    mergers._read = _read
    print(SYNTHETIC)
