"""Synthetic stand-ins for the FMP as-reported tables of the fundamentals schema, so the notebook of
usa_statements_as_reported() can be published without the licensed data of FMP.

use() points the read of as_reported.py at made-up rows. Five tickers have rows (SYMBOLS); another ticker has none.
Each ticker has the fiscal years 2016 to 2025 and their 40 quarters. data has a few XBRL items for each statement
(ITEMS), each a seeded random whole number that grows about 6 % each year, thus a value is the same on every call.
The items do not add up, and the full report also has the text item "documenttype". Nothing here is FMP data, and
only the function's inputs are replaced: its code runs unchanged.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import random

from arora_data import _db, as_reported

SYMBOLS = ("AAPL", "BRK-B", "JPM", "MSFT", "XOM")
YEARS = range(2016, 2026)
SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."
ITEMS = {
    "income": ("revenues", "costofgoodsandservicessold", "grossprofit", "operatingincomeloss", "netincomeloss"),
    "balance": ("assets", "liabilities", "stockholdersequity", "cashandcashequivalentsatcarryingvalue"),
    "cash_flow": ("netcashprovidedbyusedinoperatingactivities", "paymentstoacquirepropertyplantandequipment",
                  "paymentsforrepurchaseofcommonstock"),
}
ITEMS["full"] = ITEMS["income"] + ITEMS["balance"] + ITEMS["cash_flow"]
_QUARTER_ENDS = ((3, 31), (6, 30), (9, 30), (12, 31))
_KEYS = {sql: key for key, sql in as_reported._SQL.items()}


def _rows(statement: str, period: str, ticker: str) -> list[dict]:
    rng = random.Random(f"{statement}/{ticker}/{period}")  # noqa: S311 - made-up data, not a secret
    base = rng.uniform(5e9, 5e10) / (4 if period == "quarterly" else 1)
    quarters = [0] if period == "annual" else [1, 2, 3, 4]
    rows = []
    for year in YEARS:
        for quarter in quarters:
            scale = base * 1.06 ** (year - YEARS[0] + quarter / 4)
            data: dict[str, object] = {item: round(scale * rng.uniform(0.05, 1)) for item in ITEMS[statement]}
            if statement == "full":
                data["documenttype"] = "10-K" if period == "annual" else "10-Q"
            rows.append({"ticker": ticker, "fiscal_year": year, "fiscal_quarter": f"Q{quarter}" if quarter else None,
                         "period_end_date": dt.date(year, *_QUARTER_ENDS[(quarter or 4) - 1]),
                         "reported_currency": "USD", "data": json.dumps(data)})
    return rows


async def _read(sql: str, ticker: str) -> list[dict]:
    return _rows(*_KEYS[sql], ticker) if ticker in SYMBOLS else []


def use() -> None:
    """Point usa_statements_as_reported() at the synthetic data, unless ARORA_REAL_DATA=1, and print which data is in
    use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_as_reported.py doesn't"
                           " replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    as_reported._read = _read
    print(SYNTHETIC)
