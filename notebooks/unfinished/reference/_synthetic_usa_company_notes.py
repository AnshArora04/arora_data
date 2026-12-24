"""Synthetic stand-ins for reference.company_notes (FMP), so the usa_company_notes() notebook can be published without FMP data.

use() points usa_company_notes() at made-up rows and blocks every other read of the database. The tickers are real tickers, so the notebook calls are the same with real data. The
titles, symbols and dates are made up from a seeded random generator, thus they are the same on each run. Nothing here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os
import random

from arora_data import _db, usa_company_notes

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

_rng = random.Random("reference.company_notes")  # noqa: S311 - made-up data, not a secret

_TODAY = dt.date(2026, 12, 16)
_MATURED = 2026  # a note due before this year is not read again


def _notes(ticker: str, count: int) -> list[dict]:
    rows = []
    for _ in range(count):
        year = _rng.randint(2024, 2055)
        rows.append({"ticker": ticker, "cik": f"{9_000_000 + len(ticker):010d}",
                     "title": f"{_rng.randint(0, 6000) / 1000:.3f}% Notes due {year}", "note_symbol": ticker,
                     "exchange": _rng.choice(["NASDAQ", "NYSE", None]),
                     "as_of": _TODAY - dt.timedelta(days=49 if year < _MATURED else 0)})
    return sorted(rows, key=lambda r: (r["title"], r["note_symbol"]))


_NOTES = {"AAPL": _notes("AAPL", 7), "JPM": _notes("JPM", 5), "MSFT": []}


async def _read(sql: str, *args: object) -> list[dict]:
    if sql == usa_company_notes._NOTES_SQL:
        return [dict(r) for r in _NOTES.get(str(args[0]), [])]
    raise RuntimeError("synthetic data has no rows for this query")


def use() -> None:
    """Point usa_company_notes() at the synthetic rows, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_usa_company_notes.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    usa_company_notes._read = _read
    print(SYNTHETIC)
