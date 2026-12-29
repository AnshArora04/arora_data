"""Daily stock bars, adjusted for splits, with the factor that gives the original price back and the factor for the
total return. Source: FMP, via market.daily_prices.

The table holds one row for each ticker and trading day, from 1990-01-02 at the earliest. 4,014 active tickers have a
bar on 2026-12-28, the newest day on 2026-12-29. The main repo writes the last 7 days each night. A nightly re-sync
writes the full history again: of each ticker with a new split or dividend, and of each active ticker one time in 28
nights. The table stores the prices as traded. stock() adjusts them for splits and leaves out most of the
large errors, with these rules:
- The main repo corrects known faults of FMP before it writes the table (since 2026-12-24): a raw price that is wrong by
  a split or a spin-off, and dividends that FMP takes too large or too small. Each correction has a written proof. Thus
  the bars of these tickers (202 in the table on 2026-12-29) are not equal to what FMP sends. When FMP changes the
  prices around a corrected day and the change is not a full repair, the re-sync stops for that ticker until a person
  looks at it.
- Errors of more than 5 % that are proved or very probable are not given when their days are in the table
  market.price_holds. The known limits name the open ones. The table has all the days of a ticker before a first good
  day, or only the days between two dates. When a price or split_factor is wrong, the bar is left out. When only
  total_return_factor is wrong, the bar stays, and its total_return_factor is None. In a Polars table, a product with
  it is null with no error, and mean, sum and max skip these days: read the warning. Each call gives one warning with
  each ticker and its days, and it names the two kinds apart. A ticker with no day left gives no bars and the warning.
  When the main repo corrects the fault, the values come back. A history can thus start late, end early or have a
  hole: two bars next to a hole are not next to each other in time, and a return over the hole is a return of many
  days. When the table cannot be read, the call raises.
- Some histories are short or missing. They have one of these causes:
  - FMP's raw series can start years after the first split-adjusted price, mostly after a merger or a symbol change (22
    active tickers on 2026-12-29). No bar exists before that start.
  - After a symbol change, the older bars can stay under the old symbol. stock() does not follow a symbol change: ask
    for the old symbol too (symbol_changes() gives the changes since 2026-02-19).
  - Most delisted tickers have no bar, and stock() raises ValueError for them (in a list with a stored ticker: a
    warning). Some have only their last weeks. Thus a study over many years that uses only these bars leaves out most
    companies that failed or were bought.
  - A symbol can be used again. For a few tickers, the oldest bars are of an older fund or company with the same symbol.
- open, high, low and close are split-adjusted: the stored price x split_factor. volume is the stored volume /
  split_factor. Thus a 4:1 split gives no step on its day. stock() does not round the prices. volume has 12 digits and
  can hold a part of a share: after many reverse splits, a whole number would become 0.
- Original price, as traded on that day = close / split_factor, and the same for open, high and low. Original volume =
  volume x split_factor, rounded to a whole number. Total-return price = close x total_return_factor. Do not multiply
  by split_factor: it is in the price already.
- The factors are relative to the newest stored bar. split_factor is 1 there, but not for a ticker with an open split
  fault. total_return_factor is 1 too, but when the next trading day is an ex-date, it can already hold that dividend:
  it is then lower by the dividend (29 tickers on 2026-12-28). When the fault of a ticker goes on until today, stock()
  does not give the newest bar, or gives it with no total_return_factor. After each new split, FMP changes all the
  older bars, and the re-sync stores them: each older price and volume of stock() is then another number. After each
  new dividend, the total-return price of each older day changes. In one call, all the prices have the same base, thus
  their ratio is a return (see the known limits). Do not mix prices from calls on different days.
- The factors come from the FMP price series and the corrections above, not from market.stock_splits or
  market.dividends. These 2 tables hold FMP's lists as sent: splits() can give a split that did not occur, and
  dividends() an amount that does not fit the price. Do not adjust a price with them. FMP also puts many spin-offs into
  split_factor, as if they were a split: all the older prices are then lower than traded. The step can be about 1 % or
  more than 20 %. The price is then right for a return, because it takes out the fall of the price on the spin-off
  date.
- Between two steps, split_factor changes a little from day to day, because FMP rounds the prices: the original price
  to a cent, and the split-adjusted price too for many tickers. The error is mostly in the 5th digit, and up to about
  0.5 % when the traded price is near 1 USD. Thus an original price from before 2001 can differ by half a cent from the
  real trade.
- volume is right only for real splits. A spin-off does not change the number of shares, but it is in split_factor.
  Thus the volume of the days before a spin-off is too high by the same step. Use the original volume there. For an old
  market cap, use the original close and the number of shares of that day, not the split-adjusted close.
- A day with no trade in a small ETF can have a flat bar (open = high = low = close) with volume 0.
- currency is the currency of the prices. It is USD in all rows on 2026-12-29. For the exchange of a
  ticker, use stock_list().
- KNOWN LIMITS (Coverage). FMP can change old values in any night, thus each count is right only for its date. The main
  repo loads corrections all the time: a fault that is known today can be corrected tomorrow.
  - A proved error of 5 % or less stays in the rows (at least 8 tickers on 2026-12-29), and also each error that is
    not in market.price_holds.
  - FMP makes the total return from its own dividend list. When an amount in that list is wrong or missing, or FMP does
    not take it, the return of that day is wrong, and with it the total-return price of each older day. This day does
    not change a return between two days on the same side of it. On 2026-12-29, the total return of 233 of 2,336 tickers
    with listed dividends differs from the listed dividends by more than 2 % over the days that stock() gives (117 of
    them by more than 5 %), and of 61 tickers in the last 10 years (20 by more than 5 %). The count does not say which
    side is wrong: after a correction of the main repo, the list still has the wrong amount. It does not show an amount
    that is wrong in the list and in the return. It also leaves out the tickers with no listed dividend, and
    total_return_factor can have a false step there too, also for one day only. Thus it is not a count of the wrong
    returns.
  - On some days, total_return_factor leaves its level and comes back within 3 trading days, with no dividend. The total
    return of these days is wrong, or the price is. The error is above 0.5 % in at least 273 tickers and above 5 % in at
    least 47 tickers (2026-12-29). These days are not left out. On at least one day, the bars of a group of tickers are
    probably of only a part of the day: the volume is much too small, and the close can be wrong.
  - FMP can change old values with no new split or dividend. Since 2026-12-29, the main repo checks a new history of FMP
    before it stores it. When a factor of the bars older than about 65 days changed by more than 2 %, and not by the
    same ratio on all days, or when more than one of their raw closes changed by more than 1 %, the old bars keep their
    returns (their factors can all move by one ratio) until a person decides. When FMP moved the newest raw prices, the
    ticker gets no new bars until FMP repairs them or a person decides: its history then ends early, with no warning.
    The check does not know which side is right, so a wrong stored value stays too. A smaller change goes in (at an
    adjusted price below about 1 USD also a larger one), and a new fault in the last 65 days. A full load of a ticker
    from 1990 has no such check. Thus a price of an old day, and also a return between two old days, can still differ
    between two reads. To get the same result again, keep the rows of the first read.
  - FMP lists some splits two times, with a wrong ratio, or when no split occurred, and it does not list some splits and
    exchanges of shares. stock() has the split in the price: a false split makes all the older prices and volumes wrong
    by its ratio, and a missing one leaves a step. FMP's raw price can also hold the ratio of a split already: then the
    ratio is in the price of stock() two times. The cases that are proved or very probable are left out (2026-12-29).
    The search went through all listed splits since 1990. Of the falls of more than about 14 %, the rises of more than
    about 30 %, the steps near a split ratio and the jumps of one to ten days, only the most suspicious ones were read,
    and most of those with a large volume were not. It did not cover smaller steps, or a wrong price with no step: more
    cases are possible.
  - For at least 12 tickers (2026-12-29), the original price of some days is wrong. On days with a trade, their
    split-adjusted price has no known error of more than 5 %. For at least 5 of them, the value of a spin-off is in the
    stored price and not in split_factor: the older prices are lower than traded, but right for a return, and the
    original price cannot be calculated. For at least 3 of the 12, the volume of these days is wrong too. These bars are
    not left out.
  - For at least 31 tickers (2026-12-29), the bars of days with no trade are wrong, and they are not left out: about
    13,000 bars, mostly 5 to 47 % off. Do not use a bar with volume 0 as a price at which someone traded.
  - At least 44 split days are not decided (2026-12-29): the total return or the price can have a false step there.
  - For at least 18 more tickers (2026-12-29), the stored price of some days or years is probably wrong and not left
    out.
  - Some old prices have a short jump of one or a few days, and then come back. Many of these prices are real, and some
    are wrong. Only the bars that are very probably wrong are left out, and stock() does not mark the others.
  - The volume is not proved against a second source. Some old volumes are wrong.
- With a quote, open and close are the split-adjusted prices times forex(currency, quote) that day, or the close of the
  latest earlier rate when that day has none, for at most 7 days; quote_date names the rate's day. high and low are None
  (the rate of their moment is not known), volume and the factors do not change. A bar already in quote is not
  converted. A bar before the first rate of the pair, or with no rate in the 7 days up to it, stays in the result with
  no prices, and the call gives a warning: no old rate is carried.
"""
from __future__ import annotations

import datetime as dt
from decimal import Context, Decimal
from itertools import groupby

from arora_data import _fxconv, forex
from arora_data._readers import _check_range, _read, _ticker, _tickers, _warn
from arora_data.catalog import _Row
from arora_data.dates import today_et

# shortcut: region 'us' is the only partition; add a region argument when the main repo loads a second region.
# held: the bar is on a day of market.price_holds. 'return': only total_return_factor is wrong; 'all': more than that.
# One query for both, thus the bars and the warning always agree. A range holds bad_from but not first_good_day; with
# no bad_from it holds all the older days.
_STOCK_SQL = """
SELECT ticker, date, open, high, low, close, volume, split_factor, total_return_factor, currency,
       CASE WHEN date <@ all_days THEN 'all' WHEN date <@ return_days THEN 'return' END AS held
  FROM market.daily_prices
  LEFT JOIN (SELECT ticker, range_agg(daterange(bad_from, first_good_day)) FILTER (WHERE part <> 'return') AS all_days,
                    range_agg(daterange(bad_from, first_good_day)) FILTER (WHERE part = 'return') AS return_days
               FROM market.price_holds WHERE lifted_on IS NULL GROUP BY ticker) AS holds USING (ticker)
 WHERE ticker = ANY($1) AND region = 'us' AND date >= $2 AND date <= $3
 ORDER BY ticker, date
"""

# Which of these tickers are stored at all? One index lookup each (LATERAL with LIMIT 1), only for those with no bar.
_KNOWN_SQL = """
SELECT k.ticker FROM unnest($1::text[]) AS k(ticker)
 CROSS JOIN LATERAL (SELECT 1 FROM market.daily_prices WHERE ticker = k.ticker AND region = 'us' LIMIT 1) AS stored
"""


_PRICES = ("open", "high", "low", "close")
_shares = Context(prec=forex.SIG_DIGITS).divide  # 28 digits of a small volume do not fit in a column of to_df()


class StockBar(_Row):
    """One trading day of one stock, adjusted for splits. Original price = price / split_factor. Total-return price =
    price x total_return_factor. quote is None when the prices are in currency."""

    ticker: str
    date: dt.date
    open: Decimal | None
    high: Decimal | None
    low: Decimal | None
    close: Decimal | None
    volume: Decimal | None
    split_factor: Decimal
    total_return_factor: Decimal | None
    currency: str
    quote: str | None
    quote_date: dt.date | None


def _apply_holds(rows: list[dict]) -> list[dict]:
    """The rows with no wrong part, and one warning that names the days: a day held for 'all' is left out, a day held
    for 'return' has no total_return_factor."""
    good: list[dict] = []
    days: dict[str, list[str]] = {"all": [], "return": []}
    for (ticker, held), run in groupby(rows, key=lambda r: (r["ticker"], r["held"])):
        bars = [{k: v for k, v in r.items() if k != "held"} for r in run]
        if held:
            count = f"{len(bars)} day{'s' * (len(bars) > 1)}"
            days[held].append(f"{ticker} {bars[0]['date']} to {bars[-1]['date']} ({count})")
        if held == "return":
            bars = [{**b, "total_return_factor": None} for b in bars]
        if held != "all":
            good += bars
    texts = {"all": "leaves out days with a price or a split_factor that is wrong (proved or very probable)",
             "return": "gives no total_return_factor on days where it is wrong (proved or very probable)"}
    if named := [f"{texts[k]}: {', '.join(v)}" for k, v in days.items() if v]:
        _warn(f"stock() {'; it '.join(named)}", stacklevel=3)
    return good


def _split_adjusted(bar: dict) -> dict:
    """The stored bar with its prices x split_factor and its volume / split_factor."""
    factor, volume = bar["split_factor"], bar["volume"]
    if volume is not None:
        volume = _shares(Decimal(volume), factor) + 0  # + 0 writes 1E+6 as 1000000
    return {**bar, **{p: bar[p] * factor for p in _PRICES}, "volume": volume}


async def stock(ticker: str | list[str], start: dt.date, end: dt.date | None = None, quote: str | None = None
                ) -> list[StockBar]:
    """Daily bars of one or more stocks from start to end (default: today in US/Eastern), oldest first. Source: FMP.

    ticker is the FMP ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). The prices and
    the volume are adjusted for splits. Divide a price by split_factor for the original price, as traded on that day.
    Multiply it by total_return_factor for the total-return price. The factors are relative to the newest bar: all the
    older prices change after each new split.
    A ticker that market.daily_prices does not hold raises ValueError. A stored ticker with no bar in the range gives
    [].
    Days with a proved or very probable error of more than 5 % in a price or in split_factor are left out. When only
    total_return_factor has such an error, the bar stays and its total_return_factor is None. One warning names the
    days of both kinds. Smaller errors stay, and also some large ones: read the known limits above.

    ticker can also be a list of tickers: one query reads them all, much faster than one call for each. The result is
    one flat list, sorted by ticker and then by date. A ticker of the list that the table does not hold gives no bars,
    and the call gives one warning that names each such ticker; when the table holds none of them, it raises ValueError.
    Another collection (a tuple, a set, a table column) raises TypeError.
    A read stops after 5 seconds with an error: ask for the full history of hundreds of tickers in parts.

    quote is None (the prices are in currency) or a currency that forex() can price, for example "EUR" (any case): then
    open and close are in quote, and high and low are None. A bar with no rate in the 7 days up to it has no prices (a
    warning).
    Another quote raises ValueError before the stock read.
    """
    end = end or today_et()
    _check_range(start, end)
    given = _tickers(ticker)
    quote = await _fxconv.check_quote(quote, "prices")  # first, so a bad quote raises before the stock read
    keys = [_ticker(t) or "" for t in given]
    rows = await _read(_STOCK_SQL, keys, start, end)
    stored = {r["ticker"] for r in rows}  # before the filter: a ticker with no day left is not an unknown one
    if no_bar := sorted(set(keys) - stored):
        stored |= {r["ticker"] for r in await _read(_KNOWN_SQL, no_bar)}
        unknown = [t for t, key in zip(given, keys, strict=True) if key not in stored]
        names = dict.fromkeys(map(repr, unknown))  # each one time, as the caller wrote it
        text = f"market.daily_prices has no ticker {', '.join(names)}"
        if len(unknown) == len(given):
            raise ValueError(text)
        if unknown:
            _warn(f"{text}: no bars for {'it' if len(names) == 1 else 'them'}", stacklevel=2)
    rows = [_split_adjusted(r) for r in _apply_holds(rows)]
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
        _warn(f"{len(early)} bars of {', '.join(dict.fromkeys(early))} have no {quote} rate in the "
              f"{_fxconv.MAX_CARRY.days} days up to their date: they have no prices", stacklevel=2)
    return bars
