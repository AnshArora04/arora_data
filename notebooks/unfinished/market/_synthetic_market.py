"""Synthetic stand-ins for the FMP tables of the market schema, so their notebooks can be published without FMP data.

use() points dividends() at made-up dividends. Each ticker of TICKERS pays a made-up quarterly dividend on the 10th of
February, May, August and November from 2000, and one declared dividend in the next quarter. The amount grows each
year. Each ticker has a made-up 4:1 split on 2020-06-15: dividend is 4 times adj_dividend before it. For a quote, the price
step of a past ex-date equals the dividend, in USD, and the made-up EURUSD rate of _synthetic_stock.py serves the
conversion. Nothing here is
FMP data, and only the read of the function is replaced: its code runs unchanged.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used.
"""
from __future__ import annotations

import datetime as dt
import os
import sys
import warnings
from decimal import Decimal
from pathlib import Path

from arora_data import _db, _readers, dividends, forex
from arora_data.dates import today_et

sys.path.append(str(Path(__file__).resolve().parents[2]))  # _synthetic_stock.py is in notebooks/
import _synthetic_stock  # noqa: E402  # pyright: ignore[reportMissingImports] (on sys.path at run time)

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."
TICKERS = ("AAPL", "BRK-B", "MSFT")
SPLIT = dt.date(2020, 6, 15)


def _dividends(ticker: str) -> list[dict]:
    rows = []
    for year in range(2000, today_et().year + 2):
        for month in (2, 5, 8, 11):
            ex = dt.date(year, month, 10)
            adj = Decimal("0.10") + Decimal("0.01") * (year - 2000) + Decimal(len(ticker)) / 100
            times = 4 if ex < SPLIT else 1
            rows.append({"ex_date": ex, "record_date": ex + dt.timedelta(1), "payment_date": ex + dt.timedelta(7),
                         "declaration_date": ex - dt.timedelta(14), "dividend": adj * times, "adj_dividend": adj,
                         "yield_pct": Decimal("0.5"), "frequency": "Quarterly"})
            if ex > today_et():  # the next one is declared; the later ones are not
                return rows
    return rows


async def _dividends_read(sql: str, *args: object) -> list[dict]:
    if sql not in (dividends._DIVIDENDS_SQL, dividends._STEP_SQL):
        raise RuntimeError("synthetic data has no other dividends read")
    key, start, end = args
    rows = [r for r in (_dividends(key) if key in TICKERS else []) if start <= r["ex_date"] <= end]
    if sql == dividends._STEP_SQL:  # a declared dividend has no bar yet
        return [{"ex_date": r["ex_date"], "currency": "USD", "step": r["dividend"]} for r in rows if r["ex_date"] < today_et()]
    return rows


def use() -> None:
    """Point the market functions at the synthetic data, unless ARORA_REAL_DATA=1, and print which data is in use.
    Warnings print without the file path they come from either way."""
    warnings.formatwarning = lambda message, category, *_, **__: f"{category.__name__}: {message}\n"
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_market.py doesn't replace")

    # Every connection goes through _db._pool, thus a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    dividends._read = _dividends_read
    forex._stored = _synthetic_stock._fx_stored
    _readers._read_prices = _synthetic_stock._fx_read
    print(SYNTHETIC)
