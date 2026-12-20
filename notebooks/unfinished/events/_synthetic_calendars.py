"""Synthetic stand-ins for the 4 FMP calendars of the events schema, so their notebooks can be published without FMP
data.

use() points earnings_calendar(), dividends_calendar(), splits_calendar() and ipos_calendar() at made-up rows of
made-up symbols, from 2026-01-01 to 2027-06-30. The values come from a seeded random generator, thus they are the same
on each run. Nothing here is FMP data, and only the read of the functions is replaced: their code runs unchanged.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used.
"""
from __future__ import annotations

import datetime as dt
import os
import random
from decimal import Decimal
from functools import cache
from typing import Any

from arora_data import _db, calendars

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."
FIRST, LAST = dt.date(2026, 1, 1), dt.date(2027, 6, 30)
# The day of the made-up last read: a later report has no actual value yet.
READ = dt.date(2026, 12, 18)
# (symbol, dividend frequency, payments a year); a dot and a suffix is an exchange outside the US, as in FMP.
SYMBOLS = (("ABCD", "Quarterly", 4), ("EFGH", "Monthly", 12), ("IJKL-B", "Quarterly", 4), ("1234.T", "Semi-Annual", 2),
           ("MNOP.L", "Annual", 1))
# (symbol, date, numerator, denominator): one split in the past and one to come.
SPLITS = (("IJKL-B", dt.date(2026, 9, 14), 2, 1), ("MNOP.L", dt.date(2027, 2, 1), 1, 10))
SATURDAY = 5
DECLARED = 0.6  # the part of the made-up dividends with a declaration date: many are None in prod


def _weekday(day: dt.date) -> dt.date:
    while day.weekday() >= SATURDAY:
        day += dt.timedelta(days=1)
    return day


def _dates(rng: random.Random, every: int) -> list[dt.date]:
    day, out = FIRST + dt.timedelta(days=rng.randint(5, 40)), []
    while day <= LAST:
        out.append(_weekday(day))
        day += dt.timedelta(days=every)
    return out


@cache
def _earnings() -> tuple[dict, ...]:
    rows = []
    for symbol, _, _ in SYMBOLS:
        rng = random.Random(f"events.earnings/{symbol}")  # noqa: S311 - made-up values, not security
        for day in _dates(rng, 91):
            eps = Decimal(f"{rng.uniform(-0.5, 3):.2f}")
            revenue = Decimal(f"{rng.uniform(2e8, 5e9):.0f}")
            reported = day <= READ
            rows.append({"symbol": symbol, "date": day, "eps_estimated": eps, "revenue_estimated": revenue,
                         "eps_actual": eps + Decimal(f"{rng.gauss(0, 0.1):.2f}") if reported else None,
                         "revenue_actual": revenue + Decimal(f"{rng.gauss(0, 5e7):.0f}") if reported else None,
                         "last_updated": min(day, READ)})
    # A report that moved 7 days later keeps its old row, as in prod (main repo #409).
    moved = next(r for r in rows if r["symbol"] == "EFGH" and r["date"] > READ)
    rows.append({**moved, "date": moved["date"] - dt.timedelta(days=7)})
    return tuple(rows)


@cache
def _dividends() -> tuple[dict, ...]:
    rows = []
    for symbol, frequency, per_year in SYMBOLS:
        rng = random.Random(f"events.dividends/{symbol}")  # noqa: S311 - made-up values, not security
        price = rng.uniform(20, 200)
        for ex_date in _dates(rng, 365 // per_year):
            dividend = Decimal(f"{price * rng.uniform(0.01, 0.05) / per_year:.4f}")
            # The amount before a later split is adjusted for that split.
            ratio = next((Decimal(n) / Decimal(d) for s, day, n, d in SPLITS if s == symbol and day > ex_date), 1)
            declared = ex_date - dt.timedelta(days=30) if rng.random() < DECLARED else None
            rows.append({"symbol": symbol, "ex_date": ex_date, "record_date": ex_date + dt.timedelta(days=1),
                         "payment_date": ex_date + dt.timedelta(days=14), "declaration_date": declared,
                         "dividend": dividend, "adj_dividend": (dividend / ratio).quantize(Decimal("0.000001")),
                         "yield_pct": Decimal(f"{float(dividend) * per_year / price * 100:.4f}"),
                         "frequency": frequency})
    return tuple(rows)


@cache
def _splits() -> tuple[dict, ...]:
    return tuple({"symbol": s, "date": day, "numerator": Decimal(n), "denominator": Decimal(d),
                  "split_type": "stock-split"} for s, day, n, d in SPLITS)


_IPO_FIELDS = ("symbol", "date", "exchange", "actions", "shares", "price_range", "market_cap")
_IPOS = (("QRST", dt.date(2026, 3, 12), "NASDAQ", "Priced", 5_000_000, "14.00", Decimal("310000000.00")),
         ("UVWX", dt.date(2026, 11, 19), "NYSE", "Expected", 12_500_000, "18.00 - 20.00", Decimal("640000000.00")),
         ("YZAB", dt.date(2027, 1, 14), "NASDAQ", "Expected", None, None, None))


@cache
def _ipos() -> tuple[dict, ...]:
    return tuple({**dict(zip(_IPO_FIELDS, ipo, strict=True)), "company": f"{ipo[0].title()} Example Corp"}
                 for ipo in _IPOS)


_ROWS = {calendars._EARNINGS_SQL: (_earnings, "date"), calendars._DIVIDENDS_SQL: (_dividends, "ex_date"),
         calendars._SPLITS_SQL: (_splits, "date"), calendars._IPOS_SQL: (_ipos, "date")}


async def _calendar_read(sql: str, *args: Any) -> list[dict]:
    if sql not in _ROWS:
        raise RuntimeError("synthetic data has no other calendar read")
    rows, key = _ROWS[sql]
    start, end, symbol = args
    found = [dict(r) for r in rows() if start <= r[key] <= end and symbol in (None, r["symbol"])]
    return sorted(found, key=lambda r: (r[key], r["symbol"]))


def use() -> None:
    """Point the calendar functions at the synthetic data, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something that _synthetic_calendars.py "
                           "doesn't replace")

    # Every connection goes through _db._pool, thus a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    calendars._read = _calendar_read
    print(SYNTHETIC)
