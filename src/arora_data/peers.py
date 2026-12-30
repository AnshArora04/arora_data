"""The peer companies of each ticker in the platform's universe. The peers are chosen by FMP (Financial Modeling Prep, a
vendor), not by us. Each row has the ticker and the name of the peer, and its price and market cap on the as_of date.
Source: FMP, via reference.stock_peers.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-30: 45,596 rows for 4,025 tickers, all from FMP. 30,845 rows are of the newest read of their
ticker. Most tickers have 4 to 10 peers there, 10 is the most frequent number, and 73 active tickers have only 1. The
main repo reads the peers about one time each week. FMP picks the peers. A peer can be a much smaller or a much larger
company. The main repo keeps only the peers that are in reference.tickers, thus the newest read can be a part of FMP's
list. A peer can be a company that we do not follow any more or never did: then stock() can have no prices for it.

fmp_stock_peers() gives the rows as the table stores them, with these rules:
- as_of is the date (US/Eastern) of the last read of the row. A peer that FMP does not give any more stays in the table
  with its old as_of. By default fmp_stock_peers() gives only the peers of the newest read of the ticker (the rows with
  its latest as_of, operator decision of 2026-12-20). all_reads=True gives every stored row.
- When the newest read of the ticker is more than 30 days old, each call gives a warning with its date. This is so for
  1 % of the active tickers with peers (2026-12-30), and for tickers that are not active any more.
- When FMP gives an empty list for a ticker, the main repo writes nothing. Then the peers of the read before stay the
  newest read.
- 8 % of the active tickers have no peers: an empty list, with no warning.
- peer_price and peer_market_cap are FMP's values on as_of, not a history. Each can be None. A market cap of 0 is None:
  FMP has no number then.
- FMP gives the market cap of a company also in its profile (company_profiles()). When the profile of the peer is of the
  same day and the peer_market_cap is below 0.8 or above 1.25 times its market cap, peer_market_cap is None: 0.9 % of the
  rows of the newest reads (2026-12-30). One warning for the call names these peers. We do not know which of the two
  numbers is right. A peer with no profile of the same day is not tested: 25 % of these rows.
- A ticker can be its own peer (1 row).
- No quote: the table stores no currency for peer_price and peer_market_cap (a peer can be a foreign company).
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data._readers import _read, _ticker, _warn
from arora_data.catalog import _Row
from arora_data.dates import today_et

_OLD = dt.timedelta(30)  # the main repo reads the peers about one time each week

# fetch() sets the time zone to US/Eastern, thus ingested_at::date is the Eastern date. The unique index on
# (ticker, peer_ticker) serves the read.
_PEERS_SQL = """
SELECT s.ticker, s.peer_ticker, s.peer_name, s.peer_price, s.peer_market_cap, s.ingested_at::date AS as_of,
       p.market_cap AS profile_cap
  FROM reference.stock_peers s
  LEFT JOIN reference.company_profiles p ON p.ticker = s.peer_ticker AND p.ingested_at::date = s.ingested_at::date
 WHERE s.ticker = $1
 ORDER BY s.peer_ticker
"""


class StockPeer(_Row):
    """One peer of one ticker, as FMP gave it on as_of."""

    ticker: str
    peer_ticker: str
    peer_name: str | None
    peer_price: Decimal | None
    peer_market_cap: Decimal | None
    as_of: dt.date


def _too_far(cap: Decimal | None, profile_cap: Decimal | None) -> bool:
    """Whether cap is too far from the market cap of the profile of the same day. A 0 is no number."""
    return bool(cap and profile_cap and not profile_cap * 4 / 5 <= cap <= profile_cap * 5 / 4)


async def fmp_stock_peers(ticker: str, all_reads: bool = False) -> list[StockPeer]:
    """The peers of one ticker, by peer ticker. The peers are chosen by FMP, not by us. Source: FMP.

    ticker is a ticker of the platform's universe, for example "AAPL" or "BRK-B" (any case, with or without spaces at
    the ends; "BRK.B" is "BRK-B"). By default only the peers of the newest read (the latest as_of of the ticker);
    all_reads=True gives every stored row, also the peers of older reads. A newest read that is more than 30 days old
    gives a warning. A market cap that is too far from the profile of the peer is None, with a warning. A ticker with no
    peers in the table gives an empty list. A blank ticker raises ValueError.
    """
    key = _ticker(ticker) or ""
    if not key:
        raise ValueError("give a ticker, for example 'AAPL'")
    rows = await _read(_PEERS_SQL, key)
    if rows:
        newest = max(r["as_of"] for r in rows)
        if today_et() - newest > _OLD:
            _warn(f"{key}: the newest read of the peers is of {newest}", stacklevel=2)
        if not all_reads:
            rows = [r for r in rows if r["as_of"] == newest]
    hidden = [r["peer_ticker"] for r in rows if _too_far(r["peer_market_cap"], r.pop("profile_cap"))]
    if hidden:
        _warn(f"{key}: the market cap of {', '.join(hidden)} is too far from the one in the profile of the peer: it is"
              " None", stacklevel=2)
    return [StockPeer(**{**r, "peer_market_cap": None if r["peer_ticker"] in hidden else r["peer_market_cap"] or None})
            for r in rows]
