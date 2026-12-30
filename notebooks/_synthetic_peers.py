"""Synthetic stand-ins for reference.stock_peers (FMP), so the fmp_stock_peers() notebook can be published without FMP
data.

use() points fmp_stock_peers() at made-up rows and blocks every other read of the database. The tickers are real
tickers (not ZZA), so the notebook calls are the same with real data. The peers, names, prices and market caps are made
up from a seeded random generator, thus they are the same on each run. Nothing here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os
import random
from decimal import Decimal

from arora_data import _db, peers

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

_rng = random.Random("reference.stock_peers")  # noqa: S311 - made-up data, not a secret

_TODAY = dt.date(2026, 12, 18)
_UNIVERSE = ["AAPL", "MSFT", "GOOGL", "META", "NVDA", "AMZN", "BRK-B", "JPM", "BAC", "WFC", "XOM", "CVX"]


def _peers(ticker: str) -> list[dict]:
    group = _UNIVERSE[_UNIVERSE.index(ticker) // 6 * 6:][:6]
    rows = []
    for n, peer in enumerate([*(p for p in group if p != ticker), "ZZA"]):
        price = Decimal(f"{_rng.uniform(5, 500):.2f}")
        rows.append({"ticker": ticker, "peer_ticker": peer, "peer_name": f"Synthetic {peer} Inc.", "peer_price": price,
                     "peer_market_cap": price * _rng.randint(10_000_000, 5_000_000_000),
                     "as_of": _TODAY - dt.timedelta(days=0 if n % 3 else 75),
                     "profile_cap": Decimal(1) if peer == "ZZA" else None})  # ZZA: a market cap that the profile refuses
    return sorted(rows, key=lambda r: r["peer_ticker"])


_PEERS = {t: _peers(t) for t in _UNIVERSE}


async def _read(sql: str, *args: object) -> list[dict]:
    if sql == peers._PEERS_SQL:
        return [dict(r) for r in _PEERS.get(str(args[0]), [])]
    raise RuntimeError("synthetic data has no rows for this query")


def use() -> None:
    """Point fmp_stock_peers() at the synthetic rows, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_peers.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    peers._read = _read
    peers.today_et = lambda: _TODAY
    print(SYNTHETIC)
