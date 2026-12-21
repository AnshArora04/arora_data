"""Synthetic stand-ins for reference.stock_list (FMP), so the stock_list() notebook can be published without FMP data.

use() points stock_list() at made-up rows and blocks every other read of the database. The symbols are real symbols, so
the notebook calls are the same with real data. The names are made up, and 2 rows have an older as_of, as a symbol
that left the FMP list. Nothing here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os

from arora_data import _db, stock_list

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

_TODAY = dt.date(2026, 12, 19)
# (symbol, days since the last read)
_SYMBOLS = [("AAPL", 0), ("BRK-B", 0), ("SPY", 0), ("0144-HK", 0), ("CEPU-BA", 0), ("8967-T", 0), ("NTU-AX", 0),
            ("0RPV-L", 0), ("ZZOLD", 140), ("ZZGONE", 7)]
_ROWS = sorted(({"symbol": s, "name": f"Synthetic {s}", "as_of": _TODAY - dt.timedelta(days=age)}
                for s, age in _SYMBOLS), key=lambda r: r["symbol"])


async def _stock_list_read(sql: str, *args: object) -> list[dict]:
    if sql == stock_list._SYMBOL_SQL:
        return [dict(r) for r in _ROWS if r["symbol"] == args[0]]
    if sql == stock_list._LIST_SQL:
        return [dict(r) for r in _ROWS]
    raise RuntimeError("synthetic data has no rows for this query")


def use() -> None:
    """Point stock_list() at the synthetic rows, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_stock_list.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    stock_list._read = _stock_list_read
    print(SYNTHETIC)
