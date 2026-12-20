"""Synthetic stand-ins for the FMP tables of the market schema, so their notebooks can be published without FMP data.

use() points enterprise_values() at made-up rows. Each ticker of TICKERS has one row on each 30 September from 2016 to
2025. The price grows 10 % each year, the share count falls 2 % each year, and the cash and the debt are fixed parts of
the market capitalization. Nothing here is FMP data, and only the read of the function is replaced: its code runs
unchanged.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used.
"""
from __future__ import annotations

import datetime as dt
import os
from decimal import Decimal

from arora_data import _db, enterprise_values

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."
TICKERS = ("AAPL", "BRK-B", "MSFT")


def _enterprise_values(ticker: str) -> list[dict]:
    rows = []
    for i, year in enumerate(range(2016, 2026)):
        price = (Decimal(20 + len(ticker)) * Decimal("1.1") ** i).quantize(Decimal("0.01"))
        shares = int(1_000_000_000 * 0.98 ** i)
        cap = price * shares
        cash, debt = (cap * Decimal("0.05")).quantize(Decimal(1)), (cap * Decimal("0.08")).quantize(Decimal(1))
        rows.append({"date": dt.date(year, 9, 30), "stock_price": price, "number_of_shares": shares,
                     "market_capitalization": cap, "minus_cash": cash, "add_total_debt": debt,
                     "enterprise_value": cap - cash + debt})
    return rows


async def _enterprise_values_read(sql: str, *args: object) -> list[dict]:
    if sql != enterprise_values._ENTERPRISE_VALUES_SQL:
        raise RuntimeError("synthetic data has no other enterprise_values read")
    key, start, end = args
    return [r for r in (_enterprise_values(key) if key in TICKERS else []) if start <= r["date"] <= end]


def use() -> None:
    """Point the market functions at the synthetic data, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_enterprise_values.py doesn't replace")

    # Every connection goes through _db._pool, thus a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    enterprise_values._read = _enterprise_values_read
    print(SYNTHETIC)
