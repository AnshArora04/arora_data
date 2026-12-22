"""Synthetic stand-ins for reference.sec_cusip_ticker_map (SEC) and reference.cusip_ticker_map (OpenFIGI), so the
cusip_tickers() notebook can be published before anyone checks the OpenFIGI terms of use for publication.

use() points cusip_tickers() at made-up map rows and blocks every other read of the database. The tickers are real
tickers, so the notebook calls are the same with real data. The CUSIPs and names are made up. Nothing here comes from
the 2 tables.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import os

from arora_data import _db, cusip

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the OpenFIGI terms of use are not checked for publication."

# (ticker in the SEC form, ticker in the OpenFIGI form or None for no OpenFIGI row, exchange); the CUSIPs are made up.
_TICKERS = [("AAPL", "AAPL", "US"), ("MSFT", "MSFT", "US"), ("BRK-B", "BRK/B", "US"), ("ZZOLD", "ZZNEW", "US"),
            ("GOOGL", "GOOGL", "US"), ("ZZTR", "ZZTRUSD", "TRACE"), ("NVDA", None, None)]


def _rows() -> list[dict]:
    rows = []
    for n, (sec, figi, exchange) in enumerate(_TICKERS):
        code = f"Z{n:07d}0"
        rows.append({"cusip": code, "ticker": sec, "name": f"SYNTHETIC {sec} INC", "security_class": "COM",
                     "exchange": None, "list_status": "", "list_quarter": "2026q2", "resolution": "anchor",
                     "source": "sec"})
        if figi:
            rows.append({"cusip": code, "ticker": figi, "name": f"SYNTHETIC {sec} INC", "security_class": "Common Stock",
                         "exchange": exchange, "list_status": None, "list_quarter": None, "resolution": None,
                         "source": "openfigi"})
    return sorted(rows, key=lambda r: (r["source"] != "sec", r["cusip"], r["ticker"]))


_ROWS = _rows()


async def _read(sql: str, *args) -> list[dict]:
    if sql != cusip._SQL:
        raise RuntimeError("synthetic data has no rows for this query")
    code, forms = args
    return [dict(r) for r in _ROWS if r["cusip"] == code or r["ticker"] in forms]


def use() -> None:
    """Point cusip_tickers() at the synthetic rows, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_cusip.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    cusip._read = _read
    print(SYNTHETIC)
