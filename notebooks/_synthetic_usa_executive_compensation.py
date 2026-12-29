"""Synthetic stand-ins for reference.executive_compensation (FMP), so the usa_executive_compensation() notebook can be published without FMP data.

use() points usa_executive_compensation() at made-up rows and blocks every other read of the database. The tickers are real tickers, so the notebook calls are the same with real
data. The names, positions and amounts are made up from a seeded random generator, thus they are the same on each
run. Like the table, a year can hold a person two times: in 2024, a made-up later filing gives C. Person another position and
other amounts. Nothing here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os
import random
from decimal import Decimal

from arora_data import _db, usa_executive_compensation

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

_rng = random.Random("reference.executive_compensation")  # noqa: S311 - made-up data, not a secret

_EXECUTIVES = [("A. Person", "Chief Executive Officer"), ("B. Person", "Chief Financial Officer"),
               ("C. Person", "General Counsel")]


_TWICE = 2024  # the year with a later filing


def _rows(ticker: str) -> list[dict]:
    rows = []
    for year in range(2019, 2026):
        for name, position in _EXECUTIVES:
            salary = Decimal(_rng.randint(500, 3000) * 1000)
            stock = Decimal(_rng.randint(0, 25_000) * 1000)
            other = Decimal(_rng.randint(0, 900) * 100)
            for text, as_of in ((f"{name} {position}", dt.date(2026, 12, 16)),):
                rows.append({"ticker": ticker, "cik": f"{9_000_000 + len(ticker):010d}", "company_name": f"Synthetic {ticker} Inc.",
                             "year": year, "name_and_position": text, "salary": salary, "bonus": Decimal(0),
                             "stock_award": stock, "option_award": Decimal(0), "incentive_plan_compensation": Decimal(0),
                             "all_other_compensation": other, "total": salary + stock + other,
                             "filing_date": dt.date(year + 1, 3, 1), "acceptance_time": dt.datetime.combine(dt.date(year + 1, 3, 1), dt.time(16, 5)),
                             "filing_url": "https://example.com/def14a", "as_of": as_of})
    old = next(r for r in rows if r["year"] == _TWICE and r["name_and_position"].startswith("C."))
    rows.append(old | {"name_and_position": "C. Person Former General Counsel", "bonus": Decimal(50_000),
                       "total": old["total"] + 50_000, "filing_date": dt.date(2026, 3, 1),
                       "acceptance_time": dt.datetime(2026, 3, 1, 16, 5)})  # noqa: DTZ001
    return sorted(rows, key=lambda r: (-r["year"], r["name_and_position"]))


_ROWS = {t: _rows(t) for t in ("AAPL", "MSFT", "JPM")}


async def _read(sql: str, *args: object) -> list[dict]:
    rows = _ROWS.get(str(args[0]), [])
    if sql == usa_executive_compensation._TICKER_SQL:
        return [dict(r) for r in rows]
    if sql == usa_executive_compensation._YEAR_SQL:
        return [dict(r) for r in rows if r["year"] == args[1]]
    raise RuntimeError("synthetic data has no rows for this query")


def use() -> None:
    """Point usa_executive_compensation() at the synthetic rows, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_usa_executive_compensation.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    usa_executive_compensation._read = _read
    print(SYNTHETIC)
