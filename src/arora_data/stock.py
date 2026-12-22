"""Daily stock bars as traded (raw), with the factors that adjust them for splits and dividends. Source: FMP, via
market.daily_prices.

The table holds one row for each ticker and trading day, from 1990-01-02 at the earliest. 3,514 tickers have a bar from
2026-12-01 to 2026-12-18. The main repo writes the last 7 days each night, and a nightly re-sync writes the full history
of a ticker again after FMP changes it. stock() gives the rows as the table stores them, with these rules:
- Some histories are short or missing (Coverage proof of 2026-12-20, D1a and D1b). 47 active tickers start only in
  2026-10 to 2026-12, because they came in after the load of the full history. 21 active tickers start years after their
  first split-adjusted price, mostly after a merger or a symbol change, because FMP's raw series starts there. 165
  delisted tickers have no bar: stock() raises ValueError for them.
- open, high, low, close and volume are the raw values of that day, before any split. Thus the raw close of a stock
  falls to about one quarter on the first day after a 4:1 split.
- split_factor = split-adjusted close / raw close. total_return_factor = dividend-adjusted close / split-adjusted close.
  Thus split-adjusted price = raw price x split_factor, total-return price = raw price x split_factor x
  total_return_factor, and split-adjusted volume = volume / split_factor.
- The factors are relative to the newest bar: both are 1 on the newest day. After each new split or dividend, FMP
  changes the factors of all the older bars, and the re-sync stores the new values. Thus an adjusted price of an old day
  changes from one call to the next (each quarter for a dividend payer). In one call, the ratio of two adjusted prices
  is correct. Do not mix adjusted prices from calls on different days.
- The factors come from the FMP price series, not from market.stock_splits. FMP also adjusts split_factor for some
  spin-offs: a step of about 1 % on the spin-off date, where market.stock_splits has a ratio near 1. Between two
  steps, split_factor changes a little from day to day (in the 5th digit), because FMP rounds the adjusted close to 2
  decimals.
- A day with no trade in a small ETF can have a flat bar (open = high = low = close) with volume 0. For some ETFs,
  total_return_factor has no step on an ex-date, thus FMP's total return leaves out that dividend (114 dividends of 60
  ETFs, Coverage re-proof of 2026-12-21).
- currency is the currency of the prices (all USD on 2026-12-18). exchange is None in all the rows on 2026-12-18.
- With a quote, open and close are the stored prices times forex(currency, quote) that day, or the close of the latest
  earlier rate when that day has none, for at most 7 days; quote_date names the rate's day. high and low are None
  (the rate of their moment is not known), volume and the factors stay as stored. A bar already in quote stays as
  stored. A bar before the first rate of the pair, or with no rate in the 7 days up to it, stays in the result with no
  prices, and the call gives a warning: no old rate is carried.
"""
from __future__ import annotations

import datetime as dt
import warnings
from decimal import Decimal

from arora_data import _fxconv, forex as _fx
from arora_data._readers import _check_range, _read, _ticker
from arora_data.catalog import _Row
from arora_data.dates import today_et

# shortcut: region 'us' is the only partition; add a region argument when the main repo loads a second region.
_STOCK_SQL = """
SELECT date, open, high, low, close, volume, split_factor, total_return_factor, currency, exchange
  FROM market.daily_prices
 WHERE ticker = $1 AND region = 'us' AND date >= $2 AND date <= $3
 ORDER BY date
"""

# Is the ticker stored at all? One index lookup, for the empty result only.
_KNOWN_SQL = "SELECT 1 FROM market.daily_prices WHERE ticker = $1 AND region = 'us' LIMIT 1"


class StockBar(_Row):
    """One trading day of one stock, raw, with its two adjustment factors. quote is None for the stored prices."""

    ticker: str
    date: dt.date
    open: Decimal | None
    high: Decimal | None
    low: Decimal | None
    close: Decimal | None
    volume: int | None
    split_factor: Decimal
    total_return_factor: Decimal
    currency: str
    exchange: str | None
    quote: str | None
    quote_date: dt.date | None


async def stock(ticker: str, start: dt.date, end: dt.date | None = None, quote: str | None = None) -> list[StockBar]:
    """Daily bars of one stock from start to end (default: today in US/Eastern), oldest first. Source: FMP.

    ticker is the FMP ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). The prices and
    volume are raw, as traded. Multiply by split_factor for split-adjusted prices, and also by total_return_factor for
    total-return prices. The factors are relative to the newest bar and change after each new split or dividend. A
    ticker that market.daily_prices does not hold raises ValueError. A stored ticker with no bar in the range gives [].
    quote is None (the stored prices) or a currency that forex() can price, for example "EUR" (any case): then open and
    close are in quote, and high and low are None. A bar with no rate in the 7 days up to it has no prices (a
    warning).
    Another quote raises ValueError before the stock read.
    """
    end = end or today_et()
    _check_range(start, end)
    if quote is not None:
        quote = quote.strip().upper() if isinstance(quote, str) else quote
        # forex first, so a bad quote raises before the stock read.
        if not isinstance(quote, str) or quote not in _fx._currencies(await _fx._stored()):
            raise ValueError(f"quote {quote!r}: use a currency that forex() can price, or None for the stored prices")
    key = _ticker(ticker) or ""
    rows = await _read(_STOCK_SQL, key, start, end)
    if not rows and not await _read(_KNOWN_SQL, key):
        raise ValueError(f"market.daily_prices has no ticker {ticker!r}")
    if quote is None:
        return [StockBar(ticker=key, **r, quote=None, quote_date=None) for r in rows]
    fx = await _fxconv.read_rates({r["currency"] for r in rows}, quote, start, end)
    rate = {currency: _fxconv.rates(bars) for currency, bars in fx.items()}
    bars, early = [], 0
    for r in rows:
        if r["currency"] == quote:
            bars.append(StockBar(ticker=key, **r, quote=quote, quote_date=None))
            continue
        got = rate[r["currency"]](r["date"])
        if got is None:  # before the first rate, or after a gap of more than 7 days: the bar stays, with no prices
            early += 1
            prices: dict = {"open": None, "close": None}
            day = None
        else:
            rate_open, rate_close, day = got
            prices = {"open": _fxconv.times(r["open"], rate_open), "close": _fxconv.times(r["close"], rate_close)}
        bars.append(StockBar(ticker=key, **{**r, **prices, "high": None, "low": None}, quote=quote, quote_date=day))
    if early:
        warnings.warn(f"{early} bars of {key} have no {quote} rate in the {_fxconv.MAX_CARRY.days} days up to their "
                      "date: they have no prices", stacklevel=2)
    return bars
