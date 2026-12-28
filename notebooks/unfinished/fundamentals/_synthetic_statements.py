"""Synthetic stand-ins for the FMP statement tables of the fundamentals schema, so the notebook of statements.py can
be published without the licensed data of FMP.

use() points the reads of statements.py at made-up rows. Five tickers have rows (SYMBOLS); another ticker has none.
Each ticker has the fiscal years 2016 to 2025 (fiscal year end on December 31) and their 40 quarters. Each amount is a
seeded random number that grows about 6 % each year, thus a value is the same on every call. The amounts do not add
up: a total is not the sum of its parts. A payment (_PAYMENTS) is negative, as in prod. Nothing here is FMP data, and
only the functions' inputs are replaced: their code runs unchanged.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used.
"""
from __future__ import annotations

import datetime as dt
import os
import random
import warnings
from decimal import Decimal

import _synthetic_fx

from arora_data import _db, statements

SYMBOLS = ("AAPL", "BRK-B", "JPM", "MSFT", "XOM")
YEARS = range(2016, 2026)
SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."
_MODELS = {statements._INCOME_SQL: statements.IncomeStatement, statements._BALANCE_SQL: statements.BalanceSheet,
           statements._CASH_FLOW_SQL: statements.CashFlowStatement}
_KEYS = set(statements._Statement.model_fields)
# Payments: below 0 in prod in almost every row.
_PAYMENTS = {"capex", "investments_in_property_plant_and_equipment", "purchases_of_investments",
             "common_stock_repurchased", "net_dividends_paid", "common_dividends_paid", "preferred_dividends_paid"}
_QUARTER_ENDS = ((3, 31), (6, 30), (9, 30), (12, 31))


def _amount(rng: random.Random, field: str, scale: float) -> Decimal:
    if field.startswith("eps"):
        return Decimal(f"{scale / 1e10:.4f}")
    if "shs" in field or field.startswith("shares"):
        return Decimal(f"{rng.uniform(0.9e9, 1.1e9):.2f}")
    return Decimal(f"{(-scale if field in _PAYMENTS else scale) * rng.uniform(0.01, 1):.2f}")


def _rows(sql: str, ticker: str, period: str) -> list[dict]:
    model = _MODELS[sql]
    rng = random.Random(f"{model.__name__}/{ticker}/{period}")  # noqa: S311 - made-up data, not a secret
    base = rng.uniform(5e9, 5e10) / (4 if period == "quarterly" else 1)
    quarters = [0] if period == "annual" else [1, 2, 3, 4]
    rows = []
    for year in YEARS:
        for quarter in quarters:
            end = dt.date(year, *_QUARTER_ENDS[(quarter or 4) - 1])
            scale = base * 1.06 ** (year - YEARS[0] + quarter / 4)
            row = {field: _amount(rng, field, scale) for field in model.model_fields if field not in _KEYS}
            # fiscal_quarter of an annual row: 0 in income_statements, None in the other two tables (as in prod).
            annual_quarter = 0 if model is statements.IncomeStatement else None
            rows.append({**row, "ticker": ticker, "period": period, "fiscal_year": year,
                         "fiscal_quarter": quarter or annual_quarter, "period_end_date": end,
                         "filing_date": end + dt.timedelta(35), "reported_currency": "USD"})
    return rows


async def _read(sql: str, ticker: str, period: str) -> list[dict]:
    return _rows(sql, ticker, period) if ticker in SYMBOLS else []


def use() -> None:
    """Point the fundamentals functions at the synthetic data, unless ARORA_REAL_DATA=1, and print which data is in
    use. Warnings print without the file path they come from."""
    warnings.formatwarning = lambda message, category, *_, **__: f"{category.__name__}: {message}\n"
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_statements.py doesn't"
                           " replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    statements._read = _read
    _synthetic_fx.use()
    print(SYNTHETIC)
