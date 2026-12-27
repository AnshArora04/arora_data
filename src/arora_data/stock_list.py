"""The stocks that have daily prices in our database: the US stocks of market.daily_prices and the foreign stocks of
market.international_prices. Source: FMP (Financial Modeling Prep), via reference.tickers, reference.company_profiles
and reference.international_listings.

FMP data is for internal use only: do not publish the rows.

On 2026-12-27: 16,366 stocks, 3,571 US and 12,795 foreign. The ETFs are not in the list: etf_list() gives the full FMP
list of ETFs. The profile of the ticker tells whether it is an ETF, because reference.etfs also keeps closed ETFs, and a
company can have such a ticker now. stock() does not give the foreign prices yet.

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
"""
from __future__ import annotations

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

# The scalar subquery reads one index entry for each ticker. PostgreSQL changes an EXISTS into a scan of all the prices,
# which is longer than the time limit of the login (5 s).
# shortcut: a US stock whose last price is before 2026 is not found (there is none on 2026-12-27). Run
# test_prod_stock_list.py after a load of old US prices: it fails when there is one. Then use an earlier date.
_SQL = """
SELECT x.ticker, x.name, x.country, x.exchange, x.currency, a.is_actively_trading AS trades_now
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
 WHERE $1::text IS NULL OR replace(x.ticker, '.', '-') = $1
 ORDER BY x.ticker
"""


class Stock(_Row):
    """One stock that has daily prices in our database."""

    ticker: str
    name: str | None
    country: str | None
    exchange: str | None
    currency: str | None
    trades_now: bool | None


async def stock_list(symbol: str | None = None) -> list[Stock]:
    """Each stock that has daily prices in our database, US and foreign, by ticker, with no ETFs. Source: FMP.

    symbol, for example "BRK-B" or "SAP.DE" (any case and spacing; a dot and a dash are the same: "SAP-DE" is "SAP.DE"),
    gives a list with only that stock. A symbol that is not in the list raises ValueError.
    country is the country of the company, not of the market. stock() does not give the foreign prices yet.
    """
    if symbol is None:
        return [Stock(**r) for r in await _read(_SQL, None)]
    key = _ticker(symbol)
    rows = await _read(_SQL, key) if key else []
    if not rows:
        raise ValueError(f"{symbol!r} is not a stock with daily prices in our database (for an ETF, use etf_list())")
    return [Stock(**r) for r in rows]
