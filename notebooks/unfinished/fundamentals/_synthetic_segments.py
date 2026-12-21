"""Synthetic stand-ins for the FMP revenue segments table of the fundamentals schema, so the notebook of
revenue_segments() can be published without the licensed data of FMP.

use() points the read of segments.py at made-up rows. Five tickers have rows (SYMBOLS); another ticker has none. Each
ticker has the fiscal years 2016 to 2025 (date December 31), with the product segments and the geographic segments of
SEGMENTS. Each revenue is a seeded random number from 1 to 50 billion that grows about 6 % each year, thus a value is
the same on every call. Nothing here is FMP data, and only the function's inputs are replaced: its code runs
unchanged.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used.
"""
from __future__ import annotations

import datetime as dt
import os
import random
from decimal import Decimal

from arora_data import _db, segments

SYMBOLS = ("AAPL", "BRK-B", "JPM", "MSFT", "XOM")
YEARS = range(2016, 2026)
SEGMENTS = {"geographic": ("Americas", "Asia Pacific", "Europe"), "product": ("Product A", "Product B", "Services")}
SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."


def _rows(ticker: str, segment_type: str | None) -> list[dict]:
    rows = []
    for kind, names in sorted(SEGMENTS.items()):
        for name in names:
            rng = random.Random(f"{ticker}/{kind}/{name}")  # noqa: S311 - made-up data, not a secret
            base = rng.uniform(1e9, 5e10)
            rows += [{"ticker": ticker, "fiscal_year": year, "date": dt.date(year, 12, 31), "segment_type": kind,
                      "segment_name": name, "revenue": Decimal(f"{base * 1.06 ** (year - YEARS[0]):.2f}")}
                     for year in YEARS]
    # The order of the read: fiscal year, then segment type and name.
    rows.sort(key=lambda r: (r["fiscal_year"], r["segment_type"], r["segment_name"]))
    return [r for r in rows if segment_type in (None, r["segment_type"])]


async def _read(sql: str, ticker: str, segment_type: str | None) -> list[dict]:
    return _rows(ticker, segment_type) if ticker in SYMBOLS else []


def use() -> None:
    """Point revenue_segments() at the synthetic data, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_segments.py doesn't"
                           " replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    segments._read = _read
    print(SYNTHETIC)
