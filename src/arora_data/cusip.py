"""The ticker of a CUSIP, and the CUSIPs of a ticker, from the 2 maps that the main repo keeps for its 13F ownership
data. Sources: SEC EDGAR (the 13F Securities List), via reference.sec_cusip_ticker_map, and OpenFIGI, via
reference.cusip_ticker_map.

The information on the SEC web site is public information: a user can copy and distribute it without the permission of
the SEC. arora_data has no affiliation with the SEC, and the SEC does not endorse it. Nobody checked the OpenFIGI
terms of use for publication yet, thus the notebook shows synthetic data only.

One function serves the 2 tables, because they map the same keys (CUSIP and ticker) for the same use, and the main repo
reads the SEC map first and OpenFIGI as the fallback. The tables on 2026-12-19:
- reference.sec_cusip_ticker_map (source "sec"): 3,245 rows from the SEC 13F list of 2026q2, only the share classes of
  the platform's universe. The ticker is in the dash form ("BRK-B"). list_status is the status column of the SEC
  list ("A" added, "D" deleted, "" no change), and resolution is how the main repo found the ticker (for example
  "anchor", "sibling_own", "issuer_expand", "predecessor").
- reference.cusip_ticker_map (source "openfigi"): 33,385 rows, of which 14,275 have a ticker. The other 19,110 rows are
  CUSIPs that OpenFIGI did not resolve (the main repo keeps them so that it does not ask again): cusip_tickers() leaves
  them out. The ticker is as OpenFIGI writes it: a share class with a slash ("BRK/B"), and some tickers of a listing
  outside the US with a currency code at the end (see exchange).

3,224 CUSIPs are in both maps, and 312 of them have a different ticker in each (for example an old and a new ticker of
one company). cusip_tickers() gives the rows of both maps, the SEC rows first: it does not choose one.
"""
from __future__ import annotations

from arora_data._readers import _read
from arora_data.catalog import _Row

# The unique index on cusip and the index on ticker of each table serve this read (a BitmapOr of the 2).
_SQL = """
SELECT cusip, ticker, issuer_name AS name, security_class, NULL::text AS exchange, list_status, list_quarter,
       resolution, 'sec' AS source
  FROM reference.sec_cusip_ticker_map
 WHERE cusip = $1 OR ticker = ANY($2)
UNION ALL
SELECT cusip, ticker, name, security_type AS security_class, exchange, NULL, NULL, NULL, 'openfigi'
  FROM reference.cusip_ticker_map
 WHERE resolved AND (cusip = $1 OR ticker = ANY($2))
 ORDER BY source DESC, cusip, ticker
"""


class CusipTicker(_Row):
    """One CUSIP and its ticker, from one map."""

    cusip: str
    ticker: str | None
    name: str | None
    security_class: str | None
    exchange: str | None
    list_status: str | None
    list_quarter: str | None
    resolution: str | None
    source: str


def _forms(ticker: str) -> list[str]:
    """The forms of a share class in the 2 maps: "BRK-B" (SEC), "BRK/B" (OpenFIGI) and "BRK.B"."""
    key = ticker.strip().upper().replace(".", "-").replace("/", "-")
    return [key] if "-" not in key else [key, key.replace("-", "/"), key.replace("-", ".")]


async def cusip_tickers(cusip: str | None = None, ticker: str | None = None) -> list[CusipTicker]:
    """The rows of the SEC and the OpenFIGI CUSIP maps for one CUSIP or one ticker, the SEC rows first. Sources: SEC
    EDGAR (13F Securities List) and OpenFIGI.

    Give cusip (9 characters, for example "037833100"; any case and spacing) or ticker (for example "AAPL" or "BRK-B";
    "BRK.B" and "BRK/B" are "BRK-B"), not both. A key that no map has gives an empty list, not an error. A CUSIP can
    have a different ticker in each map: source tells which map gave the row.
    """
    if (cusip is None) == (ticker is None):
        raise ValueError("give a cusip or a ticker, not both")
    key = cusip if cusip is not None else ticker
    if not isinstance(key, str) or not key.strip():
        raise ValueError(f"{key!r} is not a {'cusip' if cusip is not None else 'ticker'}")
    if cusip is not None:
        rows = await _read(_SQL, key.strip().upper(), [])
    else:
        rows = await _read(_SQL, None, _forms(key))
    return [CusipTicker(**r) for r in rows]
