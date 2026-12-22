"""Synthetic earnings calls for function_transcripts.ipynb: the terms of FMP don't allow publishing the text.

use() points transcripts() and transcripts_series() at made-up calls, unless ARORA_REAL_DATA=1. Any other read of the
database fails, thus a cell that this file does not replace cannot show real data.
"""
from __future__ import annotations

import datetime as dt
import os
import random

from arora_data import _db, transcripts

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the transcripts of FMP can't be published."

# Labels only: the calls, their dates and their text are made up.
SYMBOLS = ("AAPL", "BF-B", "MSFT")
_FIRST_YEAR, _LAST = 2019, (2026, 2)  # the last fiscal year and quarter, like the one load of 2026-07-13
_SPEAKERS = ("Chief Executive Officer", "Chief Financial Officer", "Analyst")
_TOPICS = ("revenue", "gross margin", "guidance", "buybacks", "supply", "pricing", "demand", "costs")


def _calls(symbol: str) -> list[dict]:
    rng = random.Random(symbol)  # noqa: S311 - made-up data, not a secret
    rows = []
    for year in range(_FIRST_YEAR, _LAST[0] + 1):
        for quarter in range(1, 5):
            if (year, quarter) > _LAST:
                break
            # 3 to 5 weeks after the end of the fiscal quarter (the calendar quarter here).
            day = dt.date(year, 3 * quarter, 1) + dt.timedelta(days=rng.randint(50, 65))
            lines = [f"Operator: Welcome to the {symbol} fiscal {year} Q{quarter} earnings call. This text is "
                     "synthetic."]
            for _ in range(rng.randint(6, 12)):
                topic = rng.choice(_TOPICS)
                lines.append(f"{rng.choice(_SPEAKERS)}: Our {topic} changed by {rng.randint(-9, 15)}% this quarter.")
            rows.append({"symbol": symbol, "fiscal_year": year, "fiscal_quarter": quarter, "call_date": day,
                         "content": "\n".join(lines)})
    return rows


_ROWS = {s: _calls(s) for s in SYMBOLS}


async def _stored() -> list[dict]:
    return [{"symbol": s, "calls": len(r), "first_date": r[0]["call_date"], "latest_date": r[-1]["call_date"]}
            for s, r in _ROWS.items()]


async def _has_symbol(symbol: str) -> bool:
    return symbol in _ROWS


async def _read(symbol: str, start: dt.date | None, end: dt.date) -> list[dict]:
    return [r for r in _ROWS[symbol] if (start is None or start <= r["call_date"]) and r["call_date"] <= end]


async def _no_database():
    raise RuntimeError("synthetic data has no database: this reads something _synthetic_transcripts.py doesn't replace")


def use() -> None:
    """Point the transcripts functions at the synthetic calls, unless ARORA_REAL_DATA=1, and print which data is in
    use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return
    _db._pool = _no_database
    transcripts._stored = _stored
    transcripts._has_symbol = _has_symbol
    transcripts._calls = _read
    print(SYNTHETIC)
