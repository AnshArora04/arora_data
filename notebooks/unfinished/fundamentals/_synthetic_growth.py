"""Synthetic stand-ins for the FMP growth and owner earnings tables of the fundamentals schema, so the notebook of
growth.py can be published without the licensed data of FMP.

use() points the read of growth.py at made-up rows. Five tickers have rows (SYMBOLS); another ticker has none. Each
ticker has the fiscal years 2016 to 2025: an annual row on December 31 and, as in prod, one quarterly row for each
fiscal year (the first quarter, on March 31). A growth rate is a seeded random number from -0.3 to 0.4, an owner
earnings amount (AMOUNTS) a seeded random number from 1 to 50 billion, thus a value is the same on every call.
Nothing here is FMP data, and only the functions' inputs are replaced: their code runs unchanged.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used.
"""
from __future__ import annotations

import datetime as dt
import os
import random
import warnings
from decimal import Decimal

import _synthetic_fx

from arora_data import _db, growth

SYMBOLS = ("AAPL", "BRK-B", "JPM", "MSFT", "XOM")
YEARS = range(2016, 2026)
SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."
AMOUNTS = {"owners_earnings", "growth_capex", "maintenance_capex", "average_ppe"}
_MODELS = {growth._GROWTH_SQL: growth.FinancialGrowth, growth._OWNER_SQL: growth.OwnerEarnings}
_KEYS = {*growth._Period.model_fields, "quote", "quote_date"}


def _value(rng: random.Random, field: str) -> Decimal:
    if field in AMOUNTS:
        return Decimal(f"{rng.uniform(1e9, 5e10):.2f}")
    if field == "owners_earnings_per_share":
        return Decimal(f"{rng.uniform(0.5, 10):.6f}")
    return Decimal(f"{rng.uniform(-0.3, 0.4):.8f}")


def _rows(sql: str, ticker: str, period: str) -> list[dict]:
    model = _MODELS[sql]
    rng = random.Random(f"{model.__name__}/{ticker}/{period}")  # noqa: S311 - made-up data, not a secret
    # An annual row has fiscal_quarter 0 and ends on 12-31; a quarterly read gives the 4 fiscal quarters of each year.
    ends = [(0, 12, 31)] if period == "annual" else [(1, 3, 31), (2, 6, 30), (3, 9, 30), (4, 12, 31)]
    return [{**{f: _value(rng, f) for f in model.model_fields if f not in _KEYS}, "ticker": ticker, "period": period,
             "fiscal_year": year, "fiscal_quarter": q, "date": dt.date(year, month, day), "reported_currency": "USD"}
            for year in YEARS for q, month, day in ends]


async def _read(sql: str, ticker: str, period: str) -> list[dict]:
    return _rows(sql, ticker, period) if ticker in SYMBOLS else []


def use() -> None:
    """Point financial_growth() and owner_earnings() at the synthetic data, unless ARORA_REAL_DATA=1, and print which
    data is in use. Warnings print without the file path they come from."""
    warnings.formatwarning = lambda message, category, *_, **__: f"{category.__name__}: {message}\n"
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_growth.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    growth._read = _read
    _synthetic_fx.use()
    print(SYNTHETIC)
