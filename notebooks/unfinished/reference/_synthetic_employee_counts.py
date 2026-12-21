"""Synthetic stand-ins for reference.employee_count_history (FMP), so the employee_counts() notebook can be published
without FMP data.

use() points employee_counts() at made-up rows and blocks every other read of the database. The tickers are real
tickers, so the notebook calls are the same with real data. The counts, the CIKs and the links are made up from a
seeded random generator, thus they are the same on each run: one row each fiscal year from 2006 to 2025, and TSM with
form 20-F. Nothing here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os
import random

from arora_data import _db, employee_counts

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

# ticker: (month of the fiscal year end, form)
_TICKERS = {"AAPL": (9, "10-K"), "MSFT": (6, "10-K"), "JPM": (12, "10-K"), "XOM": (12, "10-K"), "TSM": (12, "20-F")}


def _rows(n: int, ticker: str) -> list[dict]:
    month, form = _TICKERS[ticker]
    rng = random.Random(f"reference.employee_count_history/{ticker}")  # noqa: S311 - made-up data, not a secret
    count, rows = rng.randint(5_000, 100_000), []
    for year in range(2006, 2026):
        end = dt.date(year, month, 28)
        count = round(count * rng.uniform(0.95, 1.1))
        rows.append({"ticker": ticker, "cik": f"{9_000_000 + n:010d}", "company_name": f"Synthetic {ticker} Inc.",
                     "period_of_report": end, "filing_date": end + dt.timedelta(days=60), "form_type": form,
                     "employee_count": count, "filing_url": "https://example.com"})
    return rows


_ROWS = {t: _rows(n, t) for n, t in enumerate(_TICKERS)}


async def _read(sql: str, *args: object) -> list[dict]:
    if sql == employee_counts._COUNTS_SQL:
        return [dict(r) for r in _ROWS.get(str(args[0]), [])]
    raise RuntimeError("synthetic data has no rows for this query")


def use() -> None:
    """Point employee_counts() at the synthetic rows, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_employee_counts.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    employee_counts._read = _read
    print(SYNTHETIC)
