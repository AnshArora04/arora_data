"""Synthetic stand-ins for the FMP ratio and key metric tables of the fundamentals schema, so the notebook of
ratios.py can be published without the licensed data of FMP.

use() points the read of ratios.py at made-up rows. Five tickers have rows (SYMBOLS); another ticker has none. Each
ticker has the fiscal years 2016 to 2025 (date December 31), and 30 weekly TTM rows on Sundays from 2026-04-12. A
ratio (a field that is not an amount) is a seeded random number from -0.5 to 3, an amount (AMOUNTS) a seeded random
number from 1 to 100 billion, thus a value is the same on every call. The values do not agree with each other.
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

from arora_data import _db, ratios

SYMBOLS = ("AAPL", "BRK-B", "JPM", "MSFT", "XOM")
YEARS = range(2016, 2026)
WEEKS = [dt.date(2026, 4, 12) + dt.timedelta(weeks=i) for i in range(30)]
SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."
# The fields with an amount in reported_currency (numeric(20,2) in prod); the others are ratios.
AMOUNTS = {"market_cap", "enterprise_value", "working_capital", "invested_capital", "tangible_asset_value",
           "net_current_asset_value", "free_cash_flow_to_equity", "free_cash_flow_to_firm"}
_MODELS = {ratios._RATIOS_SQL: ratios.FinancialRatios, ratios._RATIOS_TTM_SQL: ratios.FinancialRatiosTtm,
           ratios._METRICS_SQL: ratios.KeyMetrics, ratios._METRICS_TTM_SQL: ratios.KeyMetricsTtm}
_KEYS = {"ticker", "period", "fiscal_year", "date", "reported_currency", "quote", "quote_date"}


def _value(rng: random.Random, field: str) -> Decimal:
    if field in AMOUNTS:
        return Decimal(f"{rng.uniform(1e9, 1e11):.2f}")
    if field.endswith("margin"):
        return Decimal(f"{rng.uniform(-0.5, 0.6):.8f}")
    return Decimal(f"{rng.uniform(-0.5, 3):.8f}")


def _rows(sql: str, ticker: str) -> list[dict]:
    model = _MODELS[sql]
    rng = random.Random(f"{model.__name__}/{ticker}")  # noqa: S311 - made-up data, not a secret
    annual = "fiscal_year" in model.model_fields
    keys = ([{"period": "annual", "fiscal_year": y, "date": dt.date(y, 12, 31)} for y in YEARS] if annual
            else [{"date": d} for d in WEEKS])
    return [{**{f: _value(rng, f) for f in model.model_fields if f not in _KEYS}, **key, "ticker": ticker,
             "reported_currency": "USD" if annual else None} for key in keys]


async def _read(sql: str, ticker: str) -> list[dict]:
    return _rows(sql, ticker) if ticker in SYMBOLS else []


def use() -> None:
    """Point the ratio and key metric functions at the synthetic data, unless ARORA_REAL_DATA=1, and print which data
    is in use. Warnings print without the file path they come from."""
    warnings.formatwarning = lambda message, category, *_, **__: f"{category.__name__}: {message}\n"
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_ratios.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    ratios._read = _read
    _synthetic_fx.use()
    print(SYNTHETIC)
