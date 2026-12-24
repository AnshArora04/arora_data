"""Synthetic stand-ins for gov.senate_trading and gov.house_trading (FMP), so the usa_congress_trades() notebook can be
published without FMP data.

use() points usa_congress_trades() at made-up trades and blocks every other read of the database. The tickers are real
tickers, so the notebook calls are the same with real data. The members, dates, amounts and links are made up from a
seeded random generator, thus they are the same on each run. Nothing here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os
import random

from arora_data import _db, congress

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

# FMP writes a share class in more than one form; None is an asset with no ticker (for example a bond).
_SYMBOLS = ["NVDA", "AAPL", "MSFT", "JPM", "XOM", "BRK-B", "BRK/B", None]
_AMOUNTS = ["$1,001 - $15,000"] * 6 + ["$15,001 - $50,000"] * 2 + ["$50,001 - $100,000", "$100,001 - $250,000"]
_TYPES = ["Purchase", "Purchase", "Sale", "Sale (Full)", "Sale (Partial)", "Exchange"]
_FIRST = dt.date(2024, 1, 2)


def _trades(chamber: str) -> list[dict]:
    rng = random.Random(f"gov.{chamber}_trading")  # noqa: S311 - made-up data, not a secret
    members = [(f"Z{n:06d}", f"Member{n}", "Synthetic") for n in range(1, 7)]
    rows = []
    for n in range(150):
        member_id, first, last = rng.choice(members)
        day = _FIRST + dt.timedelta(days=rng.randrange(0, 1080))
        symbol = rng.choice(_SYMBOLS)
        district = "IL" if chamber == "senate" else f"IL{int(member_id[1:]):02d}"
        rows.append({"symbol": symbol, "member_id": member_id, "first_name": first, "last_name": last,
                     "office": f"{last}, {first}", "district": district, "transaction_date": day,
                     "disclosure_date": day + dt.timedelta(days=rng.randrange(5, 46)),
                     "owner": rng.choice(["Self", "Spouse", "Joint", None]),
                     "asset_description": f"Synthetic asset {symbol or 'bond'}",
                     "asset_type": "Stock" if symbol else "Corporate Bond", "transaction_type": rng.choice(_TYPES),
                     "amount": rng.choice(_AMOUNTS), "capital_gains_over_200": None, "comment": None,
                     "link": f"https://example.com/{chamber}/ptr/{n}"})
    return sorted(rows, key=lambda r: (r["transaction_date"], r["last_name"], r["first_name"], r["symbol"] or "",
                                       r["asset_description"]))


_TRADES = {chamber: _trades(chamber) for chamber in congress._CHAMBERS}


async def _read(sql: str, *args) -> list[dict]:
    for chamber, trades in _TRADES.items():
        if sql == congress._TICKER_SQL[chamber]:
            forms, start, end = args
            return [dict(r) for r in trades if r["symbol"] in forms and start <= r["transaction_date"] <= end]
        if sql == congress._RANGE_SQL[chamber]:
            start, end = args
            return [dict(r) for r in trades if start <= r["transaction_date"] <= end]
    raise RuntimeError("synthetic data has no rows for this query")


def use() -> None:
    """Point usa_congress_trades() at the synthetic trades, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_congress.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    congress._read = _read
    print(SYNTHETIC)
