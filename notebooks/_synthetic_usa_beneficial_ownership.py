"""Synthetic stand-ins for gov.beneficial_ownership (FMP), so the usa_beneficial_ownership() notebook can be published without
FMP data.

use() points usa_beneficial_ownership() at made-up reports and blocks every other read of the database. The tickers are
real tickers, so the notebook calls are the same with real data. The persons, CIKs, CUSIPs, dates and numbers are made
up from a seeded random generator, thus they are the same on each run. Nothing here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os
import random
from decimal import Decimal

from arora_data import _db, usa_beneficial_ownership as bo

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

_TICKERS = ["AAPL", "NVDA", "JPM", "BRK-B", "GOOG", "GOOGL", "TSLA"]
_TWINS = ["GOOG", "GOOGL"]  # 2 share classes of one company: one CIK
_EXIT = 9  # each 9th report has 0 shares
_PERSONS = [("Synthetic Advisers A", "IA"), ("Synthetic Holdings B", "HC"), ("Synthetic Person C", "IN"),
            ("Synthetic Insurance D", "IC, CO")]


_CIKS = {ticker: f"{9_000_000 + n:010d}" for n, ticker in enumerate(_TICKERS)}  # the own CIK of _reports()
_CIKS[_TWINS[1]] = _CIKS[_TWINS[0]]


def _reports(ticker: str) -> list[dict]:
    rng = random.Random(f"gov.beneficial_ownership/{ticker}")  # noqa: S311 - made-up data, not a secret
    own_cik, rows = _CIKS[ticker], []
    for i in range(40):
        day = dt.date(2010, 1, 4) + dt.timedelta(days=rng.randrange(0, 6000))
        person, kind = rng.choice(_PERSONS)
        if ticker == "TSLA":  # each person reports each February, for the example of all owners on one date
            day, (person, kind) = dt.date(2015 + i // 4, 2, 1 + i % 4), _PERSONS[i % 4]
        # JPM files about other issuers too, as the real table shows.
        cik = own_cik if ticker != "JPM" or i % 3 else f"{8_000_000 + i:010d}"
        shares = 0 if (i + 1) % _EXIT == 0 else rng.randrange(5_000_000, 900_000_000)
        rows.append({"symbol": ticker, "cik": cik, "cusip": f"{900_000_000 + int(cik[-3:])}", "filing_date": day,
                     "accepted_date": day, "name_of_reporting_person": person, "citizenship": "Delaware",
                     "type_of_reporting_person": kind, "sole_voting_power": shares // 10, "shared_voting_power": 0,
                     "sole_dispositive_power": shares, "shared_dispositive_power": 0,
                     "amount_beneficially_owned": shares,
                     "percent_of_class": Decimal(f"{0 if shares == 0 else rng.uniform(5, 12):.4f}"),
                     "url": f"https://example.com/{ticker}/13g/{i}",
                     "ingested_at": dt.datetime(2026, 12, 1, tzinfo=dt.UTC)})
    return sorted(rows, key=lambda r: (r["filing_date"], r["name_of_reporting_person"], r["cik"]))


_ROWS = {ticker: _reports(ticker) for ticker in _TICKERS}


async def _read(sql: str, *args) -> list[dict]:
    if sql == bo._CIK_SQL:
        return [{"ticker": t, "cik": c} for t, c in _CIKS.items() if c == _CIKS.get(args[0])]
    if sql != bo._SQL:
        raise RuntimeError("synthetic data has no rows for this query")
    tickers, start, end = args
    rows = [dict(r) for t in tickers for r in _ROWS.get(t, []) if start <= r["filing_date"] <= end]
    return sorted(rows, key=lambda r: (r["filing_date"], r["name_of_reporting_person"], r["cik"]))


def use() -> None:
    """Point usa_beneficial_ownership() at the synthetic reports, unless ARORA_REAL_DATA=1, and print which data is in
    use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_usa_beneficial_ownership.py "
                           "doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    bo._read = _read
    print(SYNTHETIC)
