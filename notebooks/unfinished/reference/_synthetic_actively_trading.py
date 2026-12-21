"""Synthetic stand-ins for reference.actively_trading_status (FMP), so the actively_trading() notebook can be
published without FMP data.

use() points actively_trading() at made-up rows and blocks every other read of the database. The symbols are real
symbols, so the notebook calls are the same with real data. The names, the dates and the status are made up. Nothing
here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os

from arora_data import _db, actively_trading

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

_LAST = dt.date(2026, 12, 19)
_WEEK = dt.timedelta(days=7)
# (symbol, first_seen, weeks since the last read that had it; 0 is actively trading)
_SYMBOLS = [("AAPL", dt.date(2026, 6, 17), 0), ("BRK-B", dt.date(2026, 6, 17), 0), ("SPY", dt.date(2026, 6, 17), 0),
            ("ZZAA-L", dt.date(2026, 7, 18), 0), ("ZZAB-V", dt.date(2026, 7, 18), 0), ("ZZAC", dt.date(2026, 6, 17), 0),
            ("ZZAD", dt.date(2026, 8, 1), 0), ("ZZAE-L", dt.date(2026, 7, 18), 1), ("ZZAF-DE", dt.date(2026, 7, 18), 3),
            ("ZZGONE", dt.date(2026, 6, 17), 12)]
_ROWS = sorted(({"symbol": s, "name": f"Synthetic {s}", "is_actively_trading": weeks == 0, "first_seen": first,
                 "last_seen": _LAST - weeks * _WEEK, "inactive_since": _LAST - (weeks - 1) * _WEEK if weeks else None}
                for s, first, weeks in _SYMBOLS), key=lambda r: r["symbol"])


async def _actively_trading_read(sql: str, *args: object) -> list[dict]:
    if sql == actively_trading._SYMBOL_SQL:
        return [dict(r) for r in _ROWS if r["symbol"] == args[0]]
    if sql == actively_trading._LIST_SQL:
        return [dict(r) for r in _ROWS]
    raise RuntimeError("synthetic data has no rows for this query")


def use() -> None:
    """Point actively_trading() at the synthetic rows, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError(
            "synthetic data has no database: this reads something _synthetic_actively_trading.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    actively_trading._read = _actively_trading_read
    print(SYNTHETIC)
