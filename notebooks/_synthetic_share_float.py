"""Synthetic stand-ins for reference.share_float (FMP), so the share_float() notebook can be published without FMP
data.

use() points share_float() at made-up rows and blocks every other read of the database. The tickers are real tickers,
so the notebook calls are the same with real data. The values are made up from a seeded random generator, thus they
are the same on each run: one row for each week from 2026-06-19 to 2026-12-18, on different days of the week as FMP
gives them. MSFT has no value in 2 weeks of September. JPM has a jump in the free float in the week of 2026-08-14, the
kind of jump that FMP gives. GOOG and GOOGL are a made-up case of a copied float: from the week of 2026-10-16 the rows
of GOOG hold the float of GOOGL, and its made-up total is 10 times larger. GOOGL has no row in the week of 2026-10-23,
thus the copy of that week is found through another date. The function gives these weeks the float of 2026-10-10. Nothing
here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os
import random
from decimal import Decimal

from arora_data import _db, share_float

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

_FRIDAYS = [dt.date(2026, 6, 19) + dt.timedelta(weeks=w) for w in range(27)]
_AFTER = (1, 0, 2, -1)  # the date of the value: so many days after the Friday, in turn
_NO_VALUE = {"MSFT": {dt.date(2026, 9, 11), dt.date(2026, 9, 18)}}


def _rows(ticker: str) -> list[dict]:
    rng = random.Random(f"reference.share_float/{ticker}")  # noqa: S311 - made-up data, not a secret
    outstanding = Decimal(rng.randint(100_000_000, 15_000_000_000))
    pct = Decimal(f"{rng.uniform(60, 99.9):.4f}")
    rows = []
    for n, day in enumerate(_FRIDAYS):
        if day in _NO_VALUE.get(ticker, ()):
            continue
        if ticker == "JPM" and day >= dt.date(2026, 8, 14):
            pct = Decimal("40.0000")  # made up: the kind of jump that FMP gives with no corporate action
        rows.append({"ticker": ticker, "date": day + dt.timedelta(_AFTER[n % 4]), "free_float_pct": pct,
                     "float_shares": (outstanding * pct / 100).quantize(Decimal(1)), "outstanding_shares": outstanding})
    return rows


_ROWS = {t: _rows(t) for t in ("AAPL", "MSFT", "BRK-B", "JPM", "XOM", "GOOGL")}
# Made up: the total of GOOG is 10 times the total of GOOGL, and from 2026-10-16 its float is a copy of GOOGL.
_ROWS["GOOG"] = [r | {"ticker": "GOOG", "outstanding_shares": 10 * r["outstanding_shares"]}
                 | ({"free_float_pct": (r["free_float_pct"] / 10).quantize(Decimal("0.0001"))} if r["date"] >= dt.date(2026, 10, 14)
                    else {"float_shares": 10 * r["float_shares"]}) for r in _ROWS["GOOGL"]]
_ROWS["GOOGL"] = [r for r in _ROWS["GOOGL"] if not dt.date(2026, 10, 19) <= r["date"] <= dt.date(2026, 10, 25)]
_COMPANY = {"GOOG": "GOOGL", "GOOGL": "GOOG"}


async def _read(sql: str, *args: object) -> list[dict]:
    if sql == share_float._COMPANY_SQL:
        return [{"ticker": _COMPANY[str(args[0])]}] if args[0] in _COMPANY else []
    if sql == share_float._FLOAT_SQL:
        return [dict(r) for k in args[0] for r in _ROWS.get(k, [])]  # type: ignore[attr-defined]
    raise RuntimeError("synthetic data has no rows for this query")


def use() -> None:
    """Point share_float() at the synthetic rows, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_share_float.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    share_float._read = _read
    print(SYNTHETIC)
