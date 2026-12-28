"""Synthetic stand-ins for filings.sec_companies and filings.filings, for the usa_industry() notebook.

use() points usa_industries() and usa_industry() at made-up companies and blocks every other read of the database. The
SIC codes, their titles and their offices are 6 lines of the public SEC list. The companies, the CIKs and the counts are
made up. AAPL, JPM, XOM, BRK-B and PFBC are real tickers, so the notebook calls are the same with real data. ZZOLD and
ZZGONE are made-up tickers: ZZOLD is the old ticker of a company that the SEC lists as ZZNEW, and ZZGONE has a company
with no stored SEC ticker.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used.
"""
from __future__ import annotations

import os

from arora_data import _db, usa_industry

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod."

_CODES = {"2834": ("PHARMACEUTICAL PREPARATIONS", "Office of Life Sciences"),
          "2911": ("PETROLEUM REFINING", "Office of Energy & Transportation"),
          "3571": ("ELECTRONIC COMPUTERS", "Office of Technology"),
          "4911": ("ELECTRIC SERVICES", "Office of Energy & Transportation"),
          "6021": ("NATIONAL COMMERCIAL BANKS", "Office of Finance"),
          "6331": ("FIRE, MARINE & CASUALTY INSURANCE", "Office of Finance")}
# (CIK, SIC code, the tickers that the SEC lists)
_COMPANIES = [("0009000001", "3571", ["AAPL"]), ("0009000002", "6021", ["JPM", "JPM-PC"]), ("0009000003", "2911", ["XOM"]),
              ("0009000004", "6331", ["BRK-A", "BRK-B"]), ("0009000005", None, ["PFBC"]),
              ("0009000006", "2834", ["ZZNEW", "ZZNEW-WT"]), ("0009000007", "4911", None)]
_FILINGS = {"ZZOLD": "0009000006", "ZZGONE": "0009000007"}  # the CIK of the latest filing under the ticker


async def _read(sql: str, *args: str) -> list[dict]:
    if sql == usa_industry._INDUSTRIES_SQL:
        return [{"sic_code": code, "industry_title": title, "office": office,
                 "companies": sum(sic == code for _, sic, _ in _COMPANIES)} for code, (title, office) in _CODES.items()]
    if sql not in (usa_industry._SEC_TICKER_SQL, usa_industry._INDUSTRY_SQL):
        raise RuntimeError("synthetic data has no rows for this query")
    ticker, by_filing = args[0], sql == usa_industry._INDUSTRY_SQL
    rows = []
    for cik, sic, tickers in _COMPANIES:
        if cik == _FILINGS.get(ticker) if by_filing else ticker in (tickers or []):
            title, office = _CODES[sic] if sic else (None, None)
            rows.append({"ticker": ticker, "cik": cik, "name": f"Synthetic Company {cik[-1]}", "sic_code": sic,
                         "industry_title": title, "office": office, "loaded": True, "sec_tickers": tickers})
    return rows


def use() -> None:
    """Point usa_industry() and usa_industries() at the synthetic companies, unless ARORA_REAL_DATA=1, and print which
    data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_usa_industry.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    usa_industry._read = _read
    print(SYNTHETIC)
