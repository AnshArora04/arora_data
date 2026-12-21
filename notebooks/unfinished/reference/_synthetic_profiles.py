"""Synthetic stand-ins for reference.company_profiles (FMP), so the company_profiles() notebook can be published
without FMP data.

use() points company_profiles() at made-up rows and blocks every other read of the database. The tickers are
real tickers, so the notebook calls are the same with real data. All the other values (names, descriptions, prices,
identifiers) are made up from a seeded random generator, thus they are the same on each run. Nothing here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os
import random
from decimal import Decimal

from arora_data import _db, profiles

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

_TODAY = dt.date(2026, 12, 18)
# (ticker, instrument_classification, is_etf, is_fund, is_adr, days since the last read)
_TICKERS = [("AAPL", "operating_company", False, False, False, 0), ("MSFT", "operating_company", False, False, False, 0),
            ("BRK-B", "operating_company", False, False, False, 0), ("TSM", "operating_company", False, False, True, 0),
            ("JPM", "operating_company", False, False, False, 1), ("XOM", "operating_company", False, False, False, 0),
            ("SPCX", "spac_shell", False, False, False, 0), ("QQQX", "pooled_vehicle", True, False, False, 0),
            ("ZZIA", "operating_company", False, False, False, 201), ("ZZIB", "operating_company", False, False, False, 201)]
_SECTORS = [("Technology", "Software"), ("Financial Services", "Banks"), ("Energy", "Oil & Gas"),
            ("Healthcare", "Biotechnology")]


def _profile(rng: random.Random, n: int, row: tuple) -> dict:
    ticker, kind, etf, fund, adr, age = row
    sector, industry = _SECTORS[n % len(_SECTORS)]
    price = Decimal(f"{rng.uniform(5, 500):.2f}")
    shares = rng.randint(10_000_000, 5_000_000_000)
    return {"ticker": ticker, "company_name": f"Synthetic {ticker} Inc.", "sector": sector, "industry": industry,
            "description": f"A made-up company with the ticker {ticker}.", "website": "https://example.com",
            "full_time_employees": rng.randint(10, 200_000), "city": "Springfield", "state": "IL", "country": "US",
            "ceo": "A. Person", "beta": Decimal(f"{rng.uniform(0.3, 2):.3f}"), "market_cap": price * shares,
            "price": price, "ipo_date": dt.date(1980 + n * 4, 1 + n, 10), "exchange": ("NASDAQ", "NYSE")[n % 2],
            "currency": "USD", "cik": None if kind == "spac_shell" else f"{9_000_000 + n:010d}",
            "isin": f"US{9_000_000_000 + n}", "cusip": f"{900_000_000 + n}", "image_url": None,
            "last_dividend": Decimal(f"{rng.uniform(0, 4):.2f}"), "volume": rng.randint(1_000, 9_000_000),
            "average_volume": rng.randint(1_000, 9_000_000), "instrument_classification": kind, "is_etf": etf,
            "is_fund": fund, "is_adr": adr, "as_of": _TODAY - dt.timedelta(days=age)}


_rng = random.Random("reference.company_profiles")  # noqa: S311 - made-up data, not a secret
_PROFILES = sorted((_profile(_rng, n, t) for n, t in enumerate(_TICKERS)), key=lambda r: r["ticker"])


async def _profiles_read(sql: str, *args: object) -> list[dict]:
    if sql == profiles._PROFILE_SQL:
        return [dict(r) for r in _PROFILES if r["ticker"] == args[0]]
    if sql == profiles._PROFILES_SQL:
        return [dict(r) for r in _PROFILES]
    raise RuntimeError("synthetic data has no rows for this query")


def use() -> None:
    """Point company_profiles() at the synthetic rows, unless ARORA_REAL_DATA=1, and print which data is in
    use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_profiles.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    profiles._read = _profiles_read
    print(SYNTHETIC)
