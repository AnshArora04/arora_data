"""Synthetic stand-ins for the tables of stock_list() (FMP), so its notebook can be published without FMP data.

use() points stock_list() at made-up rows and blocks every other read of the database. BRK-B and SAP.DE are real tickers,
so the notebook calls are the same with real data. All the values of all the rows are made up: these two have a country
and a currency that do not exist. Nothing here is FMP data.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used. Do not commit the
outputs of a real-data run.
"""
from __future__ import annotations

import datetime as dt
import os

from arora_data import _db, stock_list

SYNTHETIC = "Data: synthetic"
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP can't be published."

# (ticker, country of the company, currency of the listing, trades now)
_STOCKS = [("BRK-B", "XA", "XTS", True), ("SAP.DE", "XB", "XTS", False), ("ZZAA", "US", "USD", True), ("ZZAB", "IL", "USD", True),
           ("ZZAC", "US", "USD", False), ("ZZAD.L", "GB", "GBP", True), ("ZZAE.L", "IE", "GBP", True),
           ("ZZAF.T", "JP", "JPY", True), ("ZZAG.HK", "CN", "HKD", True), ("ZZAH.HK", "CN", "HKD", False),
           ("ZZAI-B.ST", "SE", "SEK", True), ("ZZAJ.PA", "FR", "EUR", True)]
_ROWS = sorted(({"ticker": t, "name": f"Synthetic {t}", "country": country, "currency": currency, "trades_now": trades,
                 "exchange": f"Synthetic {t.rpartition('.')[2]}" if "." in t else "Synthetic US"}
                for t, country, currency, trades in _STOCKS), key=lambda r: r["ticker"])
_ENDS = {"ZZAC": (dt.date(2030, 3, 4), "ZZAK", dt.date(2030, 3, 4)), "ZZAH.HK": (dt.date(2030, 5, 6), None, None)}  # SAP.DE stopped with no day
for _row in _ROWS:
    _row["listing_ended"], _row["new_ticker"], _row["changed"] = _ENDS.get(_row["ticker"], (None, None, None))


async def _stock_list_read(sql: str, *args: object) -> list[dict]:
    if sql == stock_list._SQL:
        return [dict(r) for r in _ROWS if args[0] in (None, r["ticker"].replace(".", "-"))]
    raise RuntimeError("synthetic data has no rows for this query")


def use() -> None:
    """Point stock_list() at the synthetic rows, unless ARORA_REAL_DATA=1, and print which data is in use."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic_stock_list.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    stock_list._read = _stock_list_read
    print(SYNTHETIC)
