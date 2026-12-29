"""Synthetic stand-ins for the FMP tables of the market schema, so their notebooks can be published without FMP data.

use() points valuation() at made-up rows. Each ticker of TICKERS has one row on each weekday from 2026-04-10 to
yesterday. The market cap is a seeded random walk; the ratios follow it from made-up earnings, book value, sales and
EBITDA. MSFT has a made-up loss from 2026-09-01, thus a negative P/E and no PEG. The amounts are in USD, but the rows
before CURRENCY have no reported_currency, as in the table. The made-up EURUSD rate of _synthetic_stock.py serves a
quote. Nothing here is FMP data, and only the read of the function is replaced: its code runs unchanged.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used.
"""
from __future__ import annotations

import datetime as dt
import math
import os
import random
import sys
import warnings
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any

from arora_data import _db, _readers, forex, valuation
from arora_data.dates import today_et

sys.path.append(str(Path(__file__).resolve().parents[2]))  # _synthetic_stock.py is in notebooks/
import _synthetic_stock  # noqa: E402  # pyright: ignore[reportMissingImports] (on sys.path at run time)

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."
TICKERS = ("AAPL", "BRK-B", "MSFT")
FIRST, LOSS = dt.date(2026, 4, 10), dt.date(2026, 9, 1)
CURRENCY = dt.date(2026, 12, 22)  # the first day on which the main repo stores it
SATURDAY = 5


def _d(x: float, places: str = "0.00000001") -> Decimal:
    return Decimal(repr(x)).quantize(Decimal(places))


@cache
def _valuations(ticker: str) -> tuple[dict, ...]:
    rng = random.Random(f"market.valuation_snapshots/{ticker}")  # noqa: S311 - made-up values, not security
    x, rows = 0.0, []
    for day in (FIRST + dt.timedelta(i) for i in range((today_et() - FIRST).days)):
        if day.weekday() >= SATURDAY:
            continue
        x = x * 0.998 + rng.gauss(0, 0.015)
        cap = 1e11 * math.exp(x)
        earnings = -2e9 if ticker == "MSFT" and day >= LOSS else 5e9
        debt_less_cash = 3e9
        ev = cap + debt_less_cash
        rows.append({"date": day, "trailing_pe": _d(cap / earnings),
                     "peg_ratio": None if earnings < 0 else _d(cap / earnings / 15),
                     "price_to_book": _d(cap / 2e10), "price_to_sales": _d(cap / 4e10),
                     "ev_to_ebitda": _d(ev / (earnings + 4e9)), "ev_to_revenue": _d(ev / 4e10),
                     "enterprise_value": _d(ev, "0.01"), "market_cap": _d(cap, "0.01"),
                     "reported_currency": "USD" if day >= CURRENCY else None})
    return tuple(rows)


async def _valuation_read(sql: str, *args: Any) -> list[dict]:
    if sql != valuation._VALUATION_SQL:
        raise RuntimeError("synthetic data has no other valuation read")
    key, start, end = args
    return [dict(r) for r in (_valuations(key) if key in TICKERS else ()) if start <= r["date"] <= end]


def use() -> None:
    """Point the market functions at the synthetic data, unless ARORA_REAL_DATA=1, and print which data is in use.
    Warnings print without the file path they come from either way."""
    warnings.formatwarning = lambda message, category, *_, **__: f"{category.__name__}: {message}\n"
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_valuation.py doesn't replace")

    # Every connection goes through _db._pool, thus a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    valuation._read = _valuation_read
    forex._stored = _synthetic_stock._fx_stored
    _readers._read_prices = _synthetic_stock._fx_read
    print(SYNTHETIC)
