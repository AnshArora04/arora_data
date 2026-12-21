"""Synthetic stand-ins for reference.symbol_changes (FMP), so the symbol_changes() notebook can be published without
FMP data.

use() points symbol_changes() at made-up rows and blocks every other read of the database. The symbols are real, so
the notebook calls are the same with real data. The names and the dates are made up. Nothing here is FMP data. As in
the table, one old symbol changes 2 times, one change is part of a chain, and one row has the same old and new symbol.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os

from arora_data import _db, symbol_changes

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

D = dt.date
# (old_symbol, new_symbol, change_date)
_CHANGES = [("ZZSA", "ZZSB", D(2026, 8, 11)), ("ZZSA", "ZZSC", D(2026, 11, 24)), ("ZZSAW", "ZZSCW", D(2026, 11, 24)),
            ("ZZSD", "ZZSE", D(2026, 3, 2)), ("ZZSE", "ZZSF", D(2026, 8, 31)), ("ZZSG", "ZZSG", D(2026, 9, 15)),
            ("ZZSH", "ZZSI", D(2026, 7, 14)), ("ZZSJ", "ZZSK", D(2026, 10, 20))]
_ROWS = sorted(({"old_symbol": old, "new_symbol": new, "change_date": day, "company_name": f"Synthetic {new}"}
                for old, new, day in _CHANGES), key=lambda r: (r["change_date"], r["old_symbol"]))


async def _symbol_changes_read(sql: str, *args: object) -> list[dict]:
    if sql != symbol_changes._CHANGES_SQL:
        raise RuntimeError("synthetic data has no rows for this query")
    return [dict(r) for r in _ROWS if args[0] in (None, r["old_symbol"], r["new_symbol"])]


def use() -> None:
    """Point symbol_changes() at the synthetic rows, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError(
            "synthetic data has no database: this reads something _synthetic_symbol_changes.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    symbol_changes._read = _symbol_changes_read
    print(SYNTHETIC)
