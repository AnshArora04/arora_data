"""The peer companies of each ticker in the platform's universe, as FMP (Financial Modeling Prep) gives them: the peer's
ticker and name, and its price and market cap on the as_of date. Source: FMP, via reference.stock_peers.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-19: 41,708 rows for 3,512 tickers, all from FMP. Most tickers have 8 to 20 peers (10 is the most
frequent count). FMP picks the peers. A peer can be a much smaller company (less than 0.001 % of the market cap of
the ticker). The main repo keeps only the peers that are in reference.tickers, thus the newest read can be a part of
FMP's list.

stock_peers() gives the rows as the table stores them, with these rules:
- The peers of one ticker can have different as_of dates, thus a row stays after its last read: probably the main
  repo does not remove a peer that FMP no longer gives (a ticker can have 8 peers from an older read and 1
  from the newest). as_of is the date (US/Eastern) of the last read of the row.
- By default stock_peers() gives only the peers of the newest read of the ticker (the rows with its latest as_of,
  operator decision of 2026-12-20). all_reads=True gives every stored row.
- peer_price and peer_market_cap are FMP's values on as_of, not a history. 7 rows have no peer_price.
- 1 row has the ticker as its own peer.
- No quote: the table stores no currency for peer_price and peer_market_cap (a peer can be a foreign company).
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

# fetch() sets the time zone to US/Eastern, thus ingested_at::date is the Eastern date. The unique index on
# (ticker, peer_ticker) serves the read.
_PEERS_SQL = """
SELECT ticker, peer_ticker, peer_name, peer_price, peer_market_cap, ingested_at::date AS as_of
  FROM reference.stock_peers
 WHERE ticker = $1
 ORDER BY peer_ticker
"""


class StockPeer(_Row):
    """One peer of one ticker, as FMP gave it on as_of."""

    ticker: str
    peer_ticker: str
    peer_name: str | None
    peer_price: Decimal | None
    peer_market_cap: Decimal | None
    as_of: dt.date


async def stock_peers(ticker: str, all_reads: bool = False) -> list[StockPeer]:
    """The peers of one ticker, by peer ticker. Source: FMP.

    ticker is a ticker of the platform's universe, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is
    "BRK-B"). By default only the peers of the newest read (the latest as_of of the ticker); all_reads=True gives
    every stored row, also the peers of older reads. A ticker with no peers in the table gives an empty list. A blank
    ticker raises ValueError.
    """
    key = _ticker(ticker) or ""
    if not key:
        raise ValueError("give a ticker, for example 'AAPL'")
    rows = await _read(_PEERS_SQL, key)
    if not all_reads and rows:
        newest = max(r["as_of"] for r in rows)
        rows = [r for r in rows if r["as_of"] == newest]
    return [StockPeer(**r) for r in rows]
