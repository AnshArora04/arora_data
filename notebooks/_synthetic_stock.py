"""Synthetic stand-in for the FMP table market.daily_prices, so its notebook can be published without FMP data.

use() points stock() at made-up daily bars. Each ticker of TICKERS gets a seeded random walk near 100 on weekdays from
1990-01-02, thus a value is the same on every call. 25 December and 1 January are the closed days of the made-up
calendar and have no bar. Each ticker has a made-up 4:1 split on 2020-06-15 (the stored prices before it are 4 times
higher) and a made-up dividend of 0.5 % of the price on each quarter end. The factors follow the rules of
market.daily_prices: split_factor and total_return_factor are 1 on the newest bar. The made-up tickers ZZHOLD (the bar)
and ZZRETURN (only total_return_factor) have a made-up fault before 2024-07-01. The made-up ticker ZZHOLE has no bar on
the open day 2024-06-20. Nothing here is FMP data, and only the read of the function is replaced: its code runs
unchanged.

For stock(..., quote="EUR"), use() also gives one made-up forex pair, EURUSD, a seeded random walk near 1.10 on
weekdays from 2000-01-03. Thus a bar before 2000 has no rate (no prices and a warning), and the other currencies of
forex() raise.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used.
"""
from __future__ import annotations

import datetime as dt
import itertools
import math
import os
import random
import warnings
from decimal import Decimal
from functools import cache

from arora_data import _db, _readers, forex, stock
from arora_data.dates import today_et

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."
HELD, GOOD = {"ZZHOLD": "all", "ZZRETURN": "return"}, dt.date(2024, 7, 1)  # made-up tickers with a fault before GOOD
TICKERS = ("AAPL", "BRK-B", "MSFT", "ZZHOLD", "ZZHOLE", "ZZRETURN")
FIRST, SPLIT = dt.date(1990, 1, 2), dt.date(2020, 6, 15)
FX_FIRST, PAIRS = dt.date(2000, 1, 3), {"EURUSD"}
_QUARTER_ENDS = {(3, 31), (6, 30), (9, 30), (12, 31)}
SATURDAY = 5
CLOSED = {(1, 1), (12, 25)}  # month and day: no made-up bar on these holidays
HOLE = ("ZZHOLE", dt.date(2024, 6, 20))  # an open day with no made-up bar


def _dec(x: float) -> Decimal:
    return Decimal(f"{x:.6f}")


@cache
def _bars(ticker: str) -> tuple[dict, ...]:
    days = [d for d in (FIRST + dt.timedelta(i) for i in range((today_et() - FIRST).days))
            if d.weekday() < SATURDAY and (d.month, d.day) not in CLOSED and (ticker, d) != HOLE]
    rng = random.Random(f"market.daily_prices/{ticker}")  # noqa: S311 - made-up prices, not security
    x, rows = 0.0, []  # x is log(split-adjusted price / 100), pulled back toward 0
    for day in days:
        open_ = 100 * math.exp(x + rng.gauss(0, 0.004))
        x = x * 0.998 + rng.gauss(0, 0.015)
        close = 100 * math.exp(x)
        times = 4 if day < SPLIT else 1  # raw = split-adjusted x 4 before the split
        rows.append({"date": day, "open": _dec(open_ * times), "high": _dec(max(open_, close) * 1.01 * times),
                     "low": _dec(min(open_, close) * 0.99 * times), "close": _dec(close * times),
                     "volume": rng.randrange(1_000_000, 50_000_000) // times,
                     "split_factor": Decimal(1) / times, "total_return_factor": Decimal(1), "listed": None,
                     "adj_listed": None, "currency": "USD"})
    # A dividend on a quarter end lowers the total-return factor of every earlier bar by 0.5 %, newest bar first.
    factor = 1.0
    for row in reversed(rows):
        row["total_return_factor"] = _dec(factor)
        if (row["date"].month, row["date"].day) in _QUARTER_ENDS:
            factor *= 0.995
    for before, row in itertools.pairwise(rows):
        if (row["date"].month, row["date"].day) in _QUARTER_ENDS:
            row["listed"] = before["close"] * before["split_factor"] / row["split_factor"] * Decimal("0.005")
            row["adj_listed"] = row["listed"] * row["split_factor"]
    return tuple(rows)


async def _stock_read(sql: str, *args: object) -> list[dict]:
    if sql == stock._CLOSED_SQL:
        first, last = args
        days = (first + dt.timedelta(i) for i in range(-10, (last - first).days + 1))  # as the SQL
        return [{"date": d} for d in days if d.weekday() < SATURDAY and (d.month, d.day) in CLOSED]
    if sql != stock._STOCK_SQL:
        raise RuntimeError("synthetic data has no other stock read")
    keys = [t for t in TICKERS if t in args[0]]  # sorted, each one time, as in the SQL
    start, end = args[1] - dt.timedelta(10), args[2] + dt.timedelta(10)  # as the SQL
    first = {t: max((r["date"] for r in _bars(t) if r["date"] < start), default=start) for t in keys}
    last = {t: min((r["date"] for r in _bars(t) if r["date"] > end), default=end) for t in keys}
    return [{"ticker": t, **r, "before_step": False, "held": HELD.get(t) if r["date"] < GOOD else None}
            for t in keys for r in _bars(t) if first[t] <= r["date"] <= end or r["date"] == last[t]]


@cache
def _rates() -> tuple[_readers.PriceBar, ...]:
    span = range((today_et() - FX_FIRST).days)
    days = [d for d in (FX_FIRST + dt.timedelta(i) for i in span) if d.weekday() < SATURDAY]
    rng = random.Random("forex.prices/EURUSD")  # noqa: S311 - made-up rates, not security
    x, rows = 0.0, []
    for day in days:
        open_ = 1.10 * math.exp(x)
        x = x * 0.999 + rng.gauss(0, 0.005)
        close = 1.10 * math.exp(x)
        rows.append(_readers.PriceBar(date=day, open=_dec(open_), high=_dec(max(open_, close)),
                                      low=_dec(min(open_, close)), close=_dec(close), volume=None,
                                      currency=None))
    return tuple(rows)


async def _fx_stored() -> set[str]:
    return set(PAIRS)


async def _fx_read(table: str, symbol: str, start: dt.date, end: dt.date) -> list[_readers.PriceBar]:
    if table != "forex.prices" or symbol not in PAIRS:
        raise RuntimeError("synthetic data has no other price read")
    return [r for r in _rates() if start <= r.date <= end]


def use() -> None:
    """Point the market functions at the synthetic data, unless ARORA_REAL_DATA=1, and print which data is in use.
    Warnings print without the file path they come from either way."""
    warnings.formatwarning = lambda message, category, *_, **__: f"{category.__name__}: {message}\n"
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_stock.py doesn't replace")

    # Every connection goes through _db._pool, thus a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    stock._read = _stock_read
    forex._stored = _fx_stored
    _readers._read_prices = _fx_read
    print(SYNTHETIC)
