"""The daily valuation ratios of each stock: P/E, PEG, P/B, P/S, EV/EBITDA and EV/revenue, with the enterprise value
and the market cap. Source: FMP, via market.valuation_snapshots.

The table holds one row for each ticker and trading day: 414,678 rows of 3,722 tickers on 2026-12-28, with dates from
2026-04-10 to 2026-12-24. valuation() gives the rows as the table stores them, with these rules:
- The main repo reads FMP's current ratios each night. It started on 2026-04-10, and it has all the trading days only
  from 2026-07-30, except 2026-08-06 (no row), and 2026-08-04 and 2026-08-05 are partial (2,747 and 5 rows, against
  about 3,100 on the other days). April has 2 days, May 12, June 18 and July 8. There is no older history.
- date is the trading day of the close that the ratios use (MARKET-CLEAN c1, 2026-12). Before c1 the rows had the day
  of the read; the main repo moved them to the trading day.
- A ratio is None when FMP gives 0 or a value above 10,000 or below -10,000. A negative ratio is kept: it is real, for
  example the P/E of a company with a loss (99,988 rows). trailing_pe is None in 111,821 rows and peg_ratio in 141,553.
- enterprise_value and market_cap are FMP's values of that day. They are None in 197 and 229 rows.
- Notes, preferred shares, units and warrants have rows too, and FMP's market_cap of such a ticker can be far from the
  one of its company profile (57 tickers on 2026-12-24 are below 0.8 or above 1.25 times that value, most of this kind).
- A ticker with no row gives []: the table has no list of the tickers that FMP does not cover.
- market_cap and enterprise_value are in the currency of the company's financial statements, not in USD, when the two
  differ. market_cap: 75 of 94 such companies agree within 2 %, and 0 agree with USD (Coverage proof of 2026-12-22).
  enterprise_value: its net debt agrees with the statements for 74 of 82 companies, and with USD for 0 (2026-12-21).
- reported_currency is that currency. The main repo stores it since 2026-12-22, when all income statements of the 2
  years before date have one currency. It is None on the older rows, with 2 currencies, with no statement, and when FMP
  converted the statements to USD but not the amounts. The main repo cannot find such a company when its exchange rate
  is within 10 % of 1, or when price_to_sales, the sales, the close or the company profile is missing. Do not take None
  as USD.
- reported_currency can be wrong for some days after FMP changes the currency of a company, until the main repo reads
  the statements again. The amounts are then in another currency than the label says. The rows written in those days
  keep the wrong currency.

With quote (a currency that forex() can price), market_cap and enterprise_value are in quote: the stored amount times
forex(reported_currency, quote) at the close of date, or of the latest earlier day, for at most 7 days; quote_date names
that day. A row already in quote stays as stored. A row with no reported_currency or no such rate keeps its row with no
amounts, and the call gives a warning. A row with a wrong reported_currency (above) gives wrong amounts with no warning.
The ratios stay as stored.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data import _fxconv
from arora_data._readers import _check_range, _read, _ticker
from arora_data.catalog import _Row

# The unique index (ticker, date) serves this read.
_VALUATION_SQL = """
SELECT date, trailing_pe, peg_ratio, price_to_book, price_to_sales, ev_to_ebitda, ev_to_revenue, enterprise_value,
       market_cap, reported_currency
  FROM market.valuation_snapshots
 WHERE ticker = $1 AND date >= $2 AND date <= $3
 ORDER BY date
"""
_AMOUNTS = _fxconv.Amounts(("enterprise_value", "market_cap"), unknown="have no reported_currency")


class Valuation(_Row):
    """The valuation ratios of one stock on one trading day."""

    ticker: str
    date: dt.date
    trailing_pe: Decimal | None
    peg_ratio: Decimal | None
    price_to_book: Decimal | None
    price_to_sales: Decimal | None
    ev_to_ebitda: Decimal | None
    ev_to_revenue: Decimal | None
    enterprise_value: Decimal | None
    market_cap: Decimal | None
    reported_currency: str | None
    quote: str | None = None  # None: the stored amounts, in reported_currency
    quote_date: dt.date | None = None


async def valuation(ticker: str, start: dt.date | None = None, end: dt.date | None = None,
                    quote: str | None = None) -> list[Valuation]:
    """The daily valuation ratios of one stock from start to end, oldest first. Source: FMP.

    ticker is the FMP ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). start and end
    are None for no limit: thus the default gives all the stored days (from 2026-04-10). A ratio is None when FMP gives
    no usable value; a negative ratio is kept. A ticker with no stored row gives [], also a ticker that is not stored.
    quote is None (the stored amounts) or a currency that forex() can price, such as "EUR": market_cap and
    enterprise_value are then in quote, and a row with no reported_currency (each row before 2026-12-22) or no rate has
    no amounts (a warning; see the module text). Another quote raises ValueError before the read.
    """
    start, end = start or dt.date.min, end or dt.date.max
    _check_range(start, end)
    quote = await _fxconv.check_quote(quote, "amounts")
    key = _ticker(ticker) or ""
    rows = await _read(_VALUATION_SQL, key, start, end)
    if quote is not None:
        rows = await _fxconv.in_quote(rows, quote, _AMOUNTS, f"valuations of {key}")
    return [Valuation(ticker=key, **r) for r in rows]
