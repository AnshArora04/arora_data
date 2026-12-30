"""The stocks that have daily prices in our database: the US stocks of market.daily_prices and the foreign stocks of
market.international_prices. Source: FMP (Financial Modeling Prep), via reference.tickers, reference.company_profiles,
reference.international_listings, reference.delisted_companies and reference.symbol_changes.

FMP data is for internal use only: do not publish the rows.

On 2026-12-27: 16,366 stocks, 3,571 US and 12,795 foreign. The ETFs are not in the list: etf_list() gives the full FMP
list of ETFs. The profile of the ticker tells whether it is an ETF, because reference.etfs also keeps closed ETFs, and a
company can have such a ticker now. stock() does not give the foreign prices yet. It also gives no prices
on the days that did not pass our checks: for a stock of this list, the prices can start late, or all be missing.

- ticker has the form of the price tables: "BRK-B" for a US stock, "SAP.DE" for a foreign stock (the part after the last
  dot is the exchange).
- A US stock is in the list when it has a price from 2026-01-01 on (on 2026-12-27, each US ticker with prices has one).
- One row is one listing: a company with 2 share classes or 2 exchanges has 2 rows. Some US rows are notes, preferred
  shares, units, rights or warrants, because FMP calls them companies. No stored column shows this.
- country is the country of the company (a 2-letter code), not of the market: a company of one country can trade in
  another one. Thus the foreign stocks have more countries (88) than markets (49), and a US stock can have a foreign
  country.
- currency is the currency of the listing. A price in pence is given in GBP (most London stocks).
- trades_now tells whether the newest read of the FMP list of trading symbols has the stock (one read each Saturday, see
  actively_trading()). It is None for a stock that this list never had (no stock on 2026-12-26).
- listing_ended is the day on which the trades under this ticker ended: the earlier of the day in FMP's list of ended
  listings (read each week) and the day of the new ticker. It can be wrong by 1 or 2 trading days. It is not the legal
  end of the listing, and a stock can trade over the counter after it. It is None for a stock that trades. The end of a
  listing is not always the end of the company: a new ticker or a move to another exchange also ends a listing. It is
  never a guess from the last price, because prices can come for days or weeks after the end. A day in the future is an
  announced end. For a stock that does not trade it is None when FMP has no day (4 stocks on 2026-12-27), or only a day
  more than 90 days before the stock left the weekly list.
- new_ticker is the ticker that replaced this one, from FMP's list of changed tickers, with a dash in place of each
  dot. It is None for a stock that trades, and for a stock with no such change in those 90 days or later. FMP's list is
  not complete, thus None does not prove that there is no new ticker. The new ticker can have stopped too.
- 9 stocks moved to the Texas Stock Exchange (TXSE) and still trade: exchange is "TXSE", trades_now is True and
  listing_ended is None. FMP has no TXSE listings, thus these 9 moves are a list in this module, from the releases of the
  companies. Their trades_now does not come from a weekly read: an end on TXSE shows only when FMP sends its day or a new
  ticker. Another stock that moved to TXSE can show its old exchange, or an end. We hold no TXSE prices.
  actively_trading() is FMP's own list, which has no TXSE listings.
"""
from __future__ import annotations

import datetime as dt

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

# The scalar subquery reads one index entry for each ticker. PostgreSQL changes an EXISTS into a scan of all the prices,
# which is longer than the time limit of the login (5 s).
# shortcut: a US stock whose last price is before 2026 is not found (there is none on 2026-12-27). Run
# test_prod_stock_list.py after a load of old US prices: it fails when there is one. Then use an earlier date.
# An ended listing: FMP can change its date, thus the newest read counts. The 90 days drop the date of an older company
# that had the same ticker: the weekly list can be late, but not by so much.
_SQL = """
SELECT x.ticker, x.name, x.country, x.exchange, x.currency, a.is_actively_trading AS trades_now,
       CASE WHEN e.delisted_date >= a.last_seen_at::date - 90 THEN e.delisted_date END AS listing_ended,
       c.new_symbol AS new_ticker, c.change_date AS changed
  FROM (SELECT t.ticker, p.country, p.exchange, p.currency,
               coalesce(p.company_name, (SELECT s.name FROM reference.stock_list s WHERE s.symbol = t.ticker)) AS name
          FROM reference.tickers t
          LEFT JOIN reference.company_profiles p ON p.ticker = t.ticker
         WHERE p.is_etf IS NOT TRUE
           AND (SELECT true FROM market.daily_prices d
                 WHERE d.region = 'us' AND d.ticker = t.ticker AND d.date >= DATE '2026-01-01' LIMIT 1)
        UNION ALL
        SELECT ticker, country, exchange, currency, name FROM reference.international_listings) x
  LEFT JOIN reference.actively_trading_status a ON a.symbol = replace(x.ticker, '.', '-')
  LEFT JOIN LATERAL (SELECT delisted_date FROM reference.delisted_companies
                      WHERE symbol = a.symbol AND NOT a.is_actively_trading
                      ORDER BY ingested_at::date DESC, delisted_date DESC LIMIT 1) e ON true
  LEFT JOIN LATERAL (SELECT new_symbol, change_date FROM reference.symbol_changes
                      WHERE old_symbol = a.symbol AND NOT a.is_actively_trading
                        AND change_date >= a.last_seen_at::date - 90
                      ORDER BY change_date DESC, id DESC LIMIT 1) c ON true
 WHERE $1::text IS NULL OR replace(x.ticker, '.', '-') = $1
 ORDER BY x.ticker
"""

# The stocks that moved to the Texas Stock Exchange with the same ticker, and their first day there. Source: the press
# release of each company (2026-09-10 to 2026-10-29); most are also in an 8-K (item 3.01) on SEC EDGAR.
_TXSE = {
    "ET": dt.date(2026, 10, 5), "SUN": dt.date(2026, 10, 5), "SUNC": dt.date(2026, 10, 5), "USAC": dt.date(2026, 10, 5),
    "DDS": dt.date(2026, 10, 5), "OBK": dt.date(2026, 10, 13), "IBOC": dt.date(2026, 10, 19),
    "CECO": dt.date(2026, 10, 19), "CFR": dt.date(2026, 11, 12),
}
_SAME_EVENT = dt.timedelta(days=5)  # an end day from FMP so near to the first day on TXSE is the move


class Stock(_Row):
    """One stock that has daily prices in our database."""

    ticker: str
    name: str | None
    country: str | None
    exchange: str | None
    currency: str | None
    trades_now: bool | None
    listing_ended: dt.date | None
    new_ticker: str | None


def _stock(row: dict) -> Stock:
    """The end is the earlier of FMP's end day and the day of the new ticker. A move to TXSE is no end."""
    changed = row.pop("changed")
    moved, ended = _TXSE.get(row["ticker"]), row["listing_ended"]
    if moved and ended and abs(ended - moved) <= _SAME_EVENT:
        row |= {"exchange": "TXSE", "trades_now": row["new_ticker"] is None}
        ended = None
    row["listing_ended"] = min((d for d in (ended, changed) if d), default=None)
    return Stock(**row)


async def stock_list(symbol: str | None = None) -> list[Stock]:
    """Each stock that has daily prices in our database, US and foreign, by ticker, with no ETFs. Source: FMP.

    symbol, for example "BRK-B" or "SAP.DE" (any case and spacing; a dot and a dash are the same: "SAP-DE" is "SAP.DE"),
    gives a list with only that stock. A symbol that is not in the list raises ValueError.
    country is the country of the company, not of the market. stock() does not give the foreign prices yet.
    For a stock that does not trade now, listing_ended is the day on which its trades on the exchange ended, not the
    legal end. It can be wrong by 1 or 2 trading days, and it is None when FMP has no day that fits. new_ticker is its
    new ticker (None does not prove that there is none: FMP's list is not complete). The 9 stocks of this module that
    moved to the Texas Stock Exchange (TXSE) trade, but we hold no TXSE prices. Another stock that moved can show its
    old exchange.
    """
    if symbol is None:
        return [_stock(r) for r in await _read(_SQL, None)]
    key = _ticker(symbol)
    rows = await _read(_SQL, key) if key else []
    if not rows:
        raise ValueError(f"{symbol!r} is not a stock with daily prices in our database (for an ETF, use etf_list())")
    return [_stock(r) for r in rows]
