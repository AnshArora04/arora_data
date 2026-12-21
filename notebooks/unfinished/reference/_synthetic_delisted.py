"""Synthetic stand-ins for reference.delisted_companies (FMP), so the delisted_companies() notebook can be published
without FMP data.

use() points delisted_companies() at made-up rows and blocks every other read of the database. The symbols and the
exchanges are real, so the notebook calls are the same with real data. The names and the dates are made up. Nothing
here is FMP data. As in the table, one symbol has 2 delistings and one delisting is in the future.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os

from arora_data import _db, delisted

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

D = dt.date
# (symbol, exchange, ipo_date, delisted_date)
_DELISTINGS = [("ZZDA", "NASDAQ", D(1999, 1, 4), D(2026, 4, 22)), ("ZZDB", "NASDAQ", D(2022, 2, 4), D(2026, 5, 6)),
               ("ZZDC-L", "LSE", D(2023, 5, 24), D(2026, 2, 3)), ("ZZDC-L", "LSE", D(2023, 5, 24), D(2026, 8, 14)),
               ("ZZDD-F", "FSX", D(2018, 10, 2), D(2026, 12, 30)), ("ZZDE", "NASDAQ", D(2017, 5, 4), D(2024, 6, 3)),
               ("ZZDF", "CBOE", D(2020, 10, 14), D(2022, 10, 7)), ("ZZDG", "AMEX", D(2022, 1, 31), D(2024, 3, 11)),
               ("ZZDH", "OTC", D(2007, 1, 25), D(2025, 9, 12)), ("ZZDI-L", "LSE", D(2011, 1, 10), D(2026, 9, 18)),
               ("ZZOLD", "NYSE", D(1990, 3, 1), D(2016, 6, 1)), ("ZZNONAME", "OTC", D(2019, 7, 1), D(2023, 2, 1))]
_ROWS = sorted(({"symbol": s, "company_name": None if s == "ZZNONAME" else f"Synthetic {s}", "exchange": ex,
                 "ipo_date": ipo, "delisted_date": day} for s, ex, ipo, day in _DELISTINGS),
               key=lambda r: (r["delisted_date"], r["symbol"]))


async def _delisted_read(sql: str, *args: object) -> list[dict]:
    if sql != delisted._DELISTED_SQL:
        raise RuntimeError("synthetic data has no rows for this query")
    symbol, start, end = args
    return [dict(r) for r in _ROWS if symbol in (None, r["symbol"])
            and (start is None or r["delisted_date"] >= start) and (end is None or r["delisted_date"] <= end)]


def use() -> None:
    """Point delisted_companies() at the synthetic rows, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_delisted.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    delisted._read = _delisted_read
    print(SYNTHETIC)
