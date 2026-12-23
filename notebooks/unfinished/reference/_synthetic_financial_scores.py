"""Synthetic stand-ins for reference.financial_scores (FMP), so the financial_scores() notebook can be published
without FMP data.

use() points financial_scores() at made-up rows and blocks every other read of the database. The tickers are real
tickers, so the notebook calls are the same with real data. The values are made up from a seeded random generator,
thus they are the same on each run: one row each Saturday from 2026-04-11 to 2026-12-19. Nothing here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os
import random
from decimal import Decimal

from arora_data import _db, financial_scores

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

_SATURDAYS = [dt.date(2026, 4, 11) + dt.timedelta(weeks=w) for w in range(37)]
_CURRENCY_FROM = dt.date(2026, 12, 12)  # made up: the older rows have no currency, as in the table


def _rows(ticker: str) -> list[dict]:
    rng = random.Random(f"reference.financial_scores/{ticker}")  # noqa: S311 - made-up data, not a secret
    assets = Decimal(rng.randint(10, 500)) * 1_000_000_000
    liabilities = (assets * Decimal(f"{rng.uniform(0.3, 0.9):.2f}")).quantize(Decimal(1))
    revenue = (assets * Decimal(f"{rng.uniform(0.3, 1.5):.2f}")).quantize(Decimal(1))
    ebit = (revenue * Decimal(f"{rng.uniform(0.05, 0.3):.2f}")).quantize(Decimal(1))
    working, retained = (assets / 10).quantize(Decimal(1)), (assets / 5).quantize(Decimal(1))
    piotroski, cap = rng.randint(3, 9), assets * 2
    rows = []
    for day in _SATURDAYS:
        cap = (cap * Decimal(f"{rng.uniform(0.95, 1.05):.4f}")).quantize(Decimal(1))
        # The Altman Z-score of a public manufacturer, from the made-up values.
        z = ((Decimal("1.2") * working + Decimal("1.4") * retained + Decimal("3.3") * ebit + revenue) / assets
             + Decimal("0.6") * cap / liabilities)
        rows.append({"ticker": ticker, "date": day, "altman_z_score": z.quantize(Decimal("0.00000001")),
                     "piotroski_score": piotroski, "working_capital": working, "total_assets": assets,
                     "retained_earnings": retained, "ebit": ebit, "market_cap": cap, "total_liabilities": liabilities,
                     "revenue": revenue, "reported_currency": "USD" if day >= _CURRENCY_FROM else None})
    return rows


_ROWS = {t: _rows(t) for t in ("AAPL", "MSFT", "BRK-B", "JPM", "XOM")}


async def _read(sql: str, *args: object) -> list[dict]:
    if sql == financial_scores._KNOWN_SQL:
        return [{"found": args[0] in _ROWS}]
    if sql == financial_scores._SCORES_SQL:
        key, start, end = args
        return [dict(r) for r in _ROWS.get(str(key), []) if start <= r["date"] <= end]  # type: ignore[operator]
    raise RuntimeError("synthetic data has no rows for this query")


def use() -> None:
    """Point financial_scores() at the synthetic rows, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_financial_scores.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    financial_scores._read = _read
    print(SYNTHETIC)
