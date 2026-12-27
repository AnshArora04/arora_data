"""Synthetic stand-ins for reference.actively_trading_status (FMP), so the actively_trading() notebook can be
published without FMP data.

use() points actively_trading() at made-up rows and blocks every other read of the database. The symbols, the names and
the dates are all made up, also the dates of the reads. Nothing here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os

from arora_data import _db, actively_trading

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

_READS = [dt.date(2026, 7, 1) + dt.timedelta(days=14 * n) for n in range(13)]  # each second Wednesday to 2026-12-16
_A, _B = _READS[:2]
# (symbol, first_seen, inactive_since)
_SYMBOLS = [("ZZ-B", _A, None), ("ZZAA-L", _B, None), ("ZZAB-V", _B, None), ("ZZAC", _A, None), ("ZZAD", _READS[7], None),
            ("ZZAE-L", _B, _READS[12]), ("ZZAF-DE", _B, _READS[10]), ("ZZAG", _A, None), ("ZZAH", _B, None),
            ("ZZGONE", _A, _READS[5])]


async def _actively_trading_read(sql: str, *args: object) -> list[dict]:
    if sql != actively_trading._SQL:
        raise RuntimeError("synthetic data has no rows for this query")
    as_of, key = args
    return [{"symbol": s, "name": f"Synthetic {s}", "first_seen": first, "inactive_since": stop,
             "read_date": max(d for d in _READS if d <= as_of)} for s, first, stop in _SYMBOLS if key in (None, s)]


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
