"""Synthetic stand-ins for gov.insider_trades (FMP), so the usa_fmp_insider_trades() notebook can be published without FMP
data.

use() points usa_fmp_insider_trades() at made-up transactions and blocks every other read of the database. The tickers
are real tickers, so the notebook calls are the same with real data. The insiders, CIKs, dates, shares and prices are
made up from a seeded random generator, thus they are the same on each run. Nothing here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os
import random
from decimal import Decimal

from arora_data import _db, fmp_insider as fi

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

_TICKERS = ["AAPL", "NVDA", "JPM", "BRK-B"]
# (transaction_type, acquisition_or_disposition, the price is 0)
_TYPES = [("S-Sale", "D", False), ("S-Sale", "D", False), ("P-Purchase", "A", False), ("A-Award", "A", True),
          ("M-Exempt", "A", True), ("F-InKind", "D", False), ("G-Gift", "D", True)]
_OWNERS = ["director", "officer: Chief Executive Officer", "officer: Chief Financial Officer", "director, officer: President"]


def _trades(n: int, ticker: str) -> list[dict]:
    rng = random.Random(f"gov.insider_trades/{ticker}")  # noqa: S311 - made-up data, not a secret
    insiders = [(f"{8_000_000 + 10 * n + i:010d}", f"Synthetic Insider {i}", rng.choice(_OWNERS)) for i in range(5)]
    rows, owned = [], {cik: rng.randrange(10_000, 2_000_000) for cik, _, _ in insiders}
    for i in range(120):
        day = dt.date(2023, 1, 3) + dt.timedelta(days=rng.randrange(0, 1440))
        cik, name, role = rng.choice(insiders)
        kind, side, free = rng.choice(_TYPES)
        shares = rng.randrange(100, 50_000)
        owned[cik] = max(owned[cik] + (shares if side == "A" else -shares), 0)
        rows.append({"symbol": ticker, "transaction_date": day, "filing_date": day + dt.timedelta(days=rng.randrange(1, 3)),
                     "form_type": "4", "company_cik": f"{9_000_000 + n:010d}", "reporting_cik": cik,
                     "reporting_name": name, "type_of_owner": role, "transaction_type": kind,
                     "acquisition_or_disposition": side, "direct_or_indirect": "D", "security_name": "Common Stock",
                     "securities_transacted": shares,
                     "price": Decimal("0") if free else Decimal(f"{rng.uniform(20, 400):.2f}"),
                     "securities_owned": owned[cik], "url": f"https://example.com/{ticker}/4/{i}"})
    return sorted(rows, key=lambda r: (r["transaction_date"], r["filing_date"], r["reporting_cik"], r["url"]))


_ROWS = {ticker: _trades(n, ticker) for n, ticker in enumerate(_TICKERS)}


async def _read(sql: str, *args) -> list[dict]:
    if sql != fi._SQL:
        raise RuntimeError("synthetic data has no rows for this query")
    ticker, start, end = args
    return [dict(r) for r in _ROWS.get(ticker, []) if start <= r["transaction_date"] <= end]


def use() -> None:
    """Point usa_fmp_insider_trades() at the synthetic transactions, unless ARORA_REAL_DATA=1, and print which data is in
    use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_fmp_insider.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    fi._read = _read
    print(SYNTHETIC)
