"""Daily stock bars as traded (raw), with the factors that adjust them for splits and dividends. Source: FMP, via
market.daily_prices.

The table holds one row for each ticker and trading day, from 1990-01-02 at the earliest. 4,015 active tickers have a
bar on 2026-12-24, the newest day on 2026-12-28. The main repo writes the last 7 days each night. A nightly re-sync
writes the full history again: of each ticker with a new split or dividend, and of each active ticker one time in 28
nights. stock() gives the rows as the table stores them, with these rules:
- The main repo corrects known faults of FMP before it writes the table (since 2026-12-24): a raw price that is wrong by
  a split or a spin-off, and dividends that FMP takes too large or too small. Each correction has a written proof. Thus
  the bars of these tickers (172 in the table on 2026-12-28) are not equal to what FMP sends. When FMP changes the
  prices around a corrected day and the change is not a full repair, the re-sync stops for that ticker until a person
  looks at it.
- Some histories are short or missing. They have one of these causes:
  - FMP's raw series can start years after the first split-adjusted price, mostly after a merger or a symbol change (22
    active tickers on 2026-12-27). No bar exists before that start.
  - After a symbol change, the older bars can stay under the old symbol. stock() does not follow a symbol change: ask
    for the old symbol too (symbol_changes() gives it).
  - Most delisted tickers have no bar, and stock() raises ValueError for them (in a list with a stored ticker: a
    warning). Some have only their last weeks. Thus a study over many years that uses only these bars leaves out most
    companies that failed or were bought.
  - A symbol can be used again. For a few tickers, the oldest bars are of an older fund or company with the same symbol.
- open, high, low, close and volume are the raw values of that day, before any split. Thus the raw close of a stock
  falls to about one quarter on the first day after a 4:1 split.
- split_factor = split-adjusted close / raw close. total_return_factor = dividend-adjusted close / split-adjusted close.
  Thus split-adjusted price = raw price x split_factor, total-return price = raw price x split_factor x
  total_return_factor, and split-adjusted volume = volume / split_factor.
- The factors are relative to the newest bar: split_factor is 1 on the newest day (except 3 tickers on 2026-12-28, with
  a wrong split or with no bar after it). total_return_factor is 1 on the newest day, but when the next trading day is
  an ex-date, it can already hold that dividend: it is then lower by the dividend (29 tickers on 2026-12-28). After each
  new split or dividend, FMP changes the factors of all the older bars, and the re-sync stores the new values. Thus an
  adjusted price of an old day changes from one call to the next (each quarter for a dividend payer). In one call, the
  ratio of two adjusted prices is correct. Do not mix adjusted prices from calls on different days.
- The factors come from the FMP price series and the corrections above, not from market.stock_splits or
  market.dividends. These 2 tables hold FMP's lists as sent: splits() can give a split that did not occur, and
  dividends() an amount that does not fit the price. Do not adjust a price with them. FMP also puts many spin-offs into
  split_factor, as if they were a split. The step can be about 1 % or more than 20 %. The split-adjusted price is then
  right for a return, because it takes out the fall of the price on the spin-off date. Between two steps, split_factor
  changes a little from day to day (in the 5th digit), because FMP rounds the adjusted close to 2 decimals.
- volume / split_factor is right only for real splits. A spin-off does not change the number of shares, but it is in
  split_factor. Thus the split-adjusted volume of the days before a spin-off is too high by the same step. Use the raw
  volume there. In the same way, do not multiply an adjusted price by a number of shares to get an old market cap:
  use the raw close and the number of shares of that day.
- A day with no trade in a small ETF can have a flat bar (open = high = low = close) with volume 0.
- currency is the currency of the prices (USD on the newest bar of each ticker on 2026-12-28). exchange is None on the
  same bars.
- KNOWN LIMITS (Coverage). FMP can change old values in any night, thus each count is right only for its date. The main
  repo loads corrections all the time: a fault that is known today can be corrected tomorrow.
  - FMP makes the total return from its own dividend list. When an amount in that list is wrong or missing, or FMP does
    not take it, the return of that day is wrong, and with it the total-return price of each older day. This day does
    not change a return between two days on the same side of it. On 2026-12-28, the total return of 254 of 2,353 tickers
    with listed dividends differs from the listed dividends by more than 2 % over the full history (148 of them by more
    than 5 %), and of 76 tickers in the last 10 years (38 by more than 5 %). The count does not say which side is wrong:
    after a correction of the main repo, the list still has the wrong amount. It does not show an amount that is wrong
    in the list and in the return. It also leaves out the tickers with no listed dividend, and total_return_factor can
    have a false step there too, also for one day only. Thus it is not a count of the wrong returns.
  - FMP can change old returns with no new dividend, and the re-sync then stores them. Thus the total-return price of an
    old day, and also a return between two old days, can differ between two reads. The new value can be better or worse.
    To get the same result again, keep the rows of the first read.
  - A split that FMP lists two times or with a wrong ratio, a split that did not occur, or a split or an exchange of
    shares that FMP does not list makes the raw price, the split-adjusted price or the return wrong, until the main repo
    corrects it. At least 12 such cases were open on 2026-12-28. The price then has a false step on that day, or hides a
    real one.
  - On 21 more split days (2026-12-28), the split is in only one of price and factor, or FMP counts one event as a split
    and as a dividend. Then the total return has a false step on that day. 54 split days are not decided.
  - For at least 27 more tickers (2026-12-28), the raw price of some days or years is wrong and not corrected. For some
    of them the price changes between two levels, and then the returns are wrong too.
  - The volume is not proved against a second source. Some old volumes are wrong.
- With a quote, open and close are the stored prices times forex(currency, quote) that day, or the close of the latest
  earlier rate when that day has none, for at most 7 days; quote_date names the rate's day. high and low are None (the
  rate of their moment is not known), volume and the factors stay as stored. A bar already in quote stays as stored. A
  bar before the first rate of the pair, or with no rate in the 7 days up to it, stays in the result with no prices, and
  the call gives a warning: no old rate is carried.
"""
from __future__ import annotations

import datetime as dt
import warnings
from decimal import Decimal

from arora_data import _fxconv
from arora_data._readers import _check_range, _read, _ticker, _tickers
from arora_data.catalog import _Row
from arora_data.dates import today_et

# shortcut: region 'us' is the only partition; add a region argument when the main repo loads a second region.
_STOCK_SQL = """
SELECT ticker, date, open, high, low, close, volume, split_factor, total_return_factor, currency, exchange
  FROM market.daily_prices
 WHERE ticker = ANY($1) AND region = 'us' AND date >= $2 AND date <= $3
 ORDER BY ticker, date
"""

# Which of these tickers are stored at all? One index lookup each (LATERAL with LIMIT 1), only for those with no bar.
_KNOWN_SQL = """
SELECT k.ticker FROM unnest($1::text[]) AS k(ticker)
 CROSS JOIN LATERAL (SELECT 1 FROM market.daily_prices WHERE ticker = k.ticker AND region = 'us' LIMIT 1) AS stored
"""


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


async def stock(ticker: str | list[str], start: dt.date, end: dt.date | None = None, quote: str | None = None
                ) -> list[StockBar]:
    """Daily bars of one or more stocks from start to end (default: today in US/Eastern), oldest first. Source: FMP.

    ticker is the FMP ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). The prices and
    volume are raw, as traded. Multiply by split_factor for split-adjusted prices, and also by total_return_factor for
    total-return prices. The factors are relative to the newest bar and change after each new split or dividend. A
    ticker that market.daily_prices does not hold raises ValueError. A stored ticker with no bar in the range gives [].

    ticker can also be a list of tickers: one query reads them all, much faster than one call for each. The result is
    one flat list, sorted by ticker and then by date. A ticker of the list that the table does not hold gives no bars,
    and the call gives one warning that names each such ticker; when the table holds none of them, it raises ValueError.
    Another collection (a tuple, a set, a table column) raises TypeError.
    A read stops after 5 seconds with an error: ask for the full history of hundreds of tickers in parts.

    quote is None (the stored prices) or a currency that forex() can price, for example "EUR" (any case): then open and
    close are in quote, and high and low are None. A bar with no rate in the 7 days up to it has no prices (a
    warning).
    Another quote raises ValueError before the stock read.
    """
    end = end or today_et()
    _check_range(start, end)
    given = _tickers(ticker)
    quote = await _fxconv.check_quote(quote, "prices")  # first, so a bad quote raises before the stock read
    keys = [_ticker(t) or "" for t in given]
    rows = await _read(_STOCK_SQL, keys, start, end)
    stored = {r["ticker"] for r in rows}
    if no_bar := sorted(set(keys) - stored):
        stored |= {r["ticker"] for r in await _read(_KNOWN_SQL, no_bar)}
        unknown = [t for t, key in zip(given, keys, strict=True) if key not in stored]
        names = dict.fromkeys(map(repr, unknown))  # each one time, as the caller wrote it
        text = f"market.daily_prices has no ticker {', '.join(names)}"
        if len(unknown) == len(given):
            raise ValueError(text)
        if unknown:
            warnings.warn(f"{text}: no bars for {'it' if len(names) == 1 else 'them'}", stacklevel=2)
    if quote is None:
        return [StockBar(**r, quote=None, quote_date=None) for r in rows]
    fx = await _fxconv.read_rates({r["currency"] for r in rows}, quote, start, end)
    rate = {currency: _fxconv.rates(bars) for currency, bars in fx.items()}
    bars, early = [], []
    for r in rows:
        if r["currency"] == quote:
            bars.append(StockBar(**r, quote=quote, quote_date=None))
            continue
        got = rate[r["currency"]](r["date"])
        if got is None:  # before the first rate, or after a gap of more than 7 days: the bar stays, with no prices
            early.append(r["ticker"])
            prices: dict = {"open": None, "close": None}
            day = None
        else:
            rate_open, rate_close, day = got
            prices = {"open": _fxconv.times(r["open"], rate_open), "close": _fxconv.times(r["close"], rate_close)}
        bars.append(StockBar(**{**r, **prices, "high": None, "low": None}, quote=quote, quote_date=day))
    if early:
        warnings.warn(f"{len(early)} bars of {', '.join(dict.fromkeys(early))} have no {quote} rate in the "
                      f"{_fxconv.MAX_CARRY.days} days up to their date: they have no prices", stacklevel=2)
    return bars
