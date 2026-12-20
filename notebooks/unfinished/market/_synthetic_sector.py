"""Synthetic stand-ins for the FMP tables of the market schema, so their notebooks can be published without FMP data.

use() points sector_pe() and sector_performance() at made-up rows. Each sector and exchange gets a seeded random walk
on weekdays from 2000-01-03: a P/E near 20 and a daily average change near 0 %. Thus a value is the same on every
call. Nothing here is FMP data, and only the read of the functions is replaced: their code runs unchanged.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used.
"""
from __future__ import annotations

import datetime as dt
import math
import os
import random
from decimal import Decimal
from functools import cache
from typing import Any

from arora_data import _db, sector
from arora_data.dates import today_et

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."
FIRST = dt.date(2000, 1, 3)
SATURDAY = 5


@cache
def _sector_days(name: str, exchange: str) -> tuple[tuple[dt.date, Decimal, Decimal], ...]:
    """(date, pe, average_change) of one sector on one exchange, oldest first."""
    rng = random.Random(f"market.sector/{name}/{exchange}")  # noqa: S311 - made-up values, not security
    x, rows = 0.0, []
    for day in (FIRST + dt.timedelta(i) for i in range((today_et() - FIRST).days)):
        if day.weekday() >= SATURDAY:
            continue
        change = rng.gauss(0, 1.2)
        x = x * 0.999 + rng.gauss(0, 0.01)
        rows.append((day, Decimal(f"{20 * math.exp(x):.4f}"), Decimal(f"{change:.6f}")))
    return tuple(rows)


async def _sector_read(sql: str, *args: Any) -> list[dict]:
    if sql not in (sector._PE_SQL, sector._PERFORMANCE_SQL):
        raise RuntimeError("synthetic data has no other sector read")
    name, start, end, exchange = args
    value = "pe" if sql == sector._PE_SQL else "average_change"
    rows = [{"sector": name, "exchange": e, "date": day, value: pe if value == "pe" else change}
            for e in sector.EXCHANGES if exchange in (None, e)
            for day, pe, change in _sector_days(str(name), e) if start <= day <= end]
    return sorted(rows, key=lambda r: (r["date"], r["exchange"]))


def use() -> None:
    """Point the market functions at the synthetic data, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_sector.py doesn't replace")

    # Every connection goes through _db._pool, thus a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    sector._read = _sector_read
    print(SYNTHETIC)
