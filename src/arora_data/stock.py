"""Daily stock bars, adjusted for splits, with the price return, the dividend return and the total return of each day.
Source: FMP, via market.daily_prices.

The table holds one row for each ticker and trading day, from 1990-01-02 at the earliest. 4,014 active tickers have a
bar on 2026-12-28, the newest day on 2026-12-29. The main repo writes the last 7 days each night. A nightly re-sync
writes the full history again: of each ticker with a new split or dividend, and of each active ticker one time in 28
nights. The table stores the prices as traded. stock() adjusts them for splits and leaves out the
days that did not pass our checks, with these rules:
- The main repo corrects known faults of FMP before it writes the table (since 2026-12-24): a raw price that is wrong by
  a split or a spin-off, and dividends that FMP takes too large or too small. Each correction has a written proof. Thus
  the bars of these tickers are not equal to what FMP sends. When FMP changes the prices around a corrected day and the
  change is not a full repair, the re-sync stops for that ticker until a person looks at it.
- Days that did not pass our checks are in the table market.price_holds, and stock() does not give them. A day that did
  not pass is not always wrong: it stays out until it is corrected or proved right. The table has all the days of a
  ticker before a first good day, or only the days between two dates. When a price or split_factor did not pass, the bar
  is left out. When only the total return did not pass, the bar stays, and its adjusted_close, dividend_return and
  total_return are None; the 2 returns are None on the day after too. In a Polars table, a sum or a product skips these
  days with no error: read the warning. Each call gives one warning with each ticker and its days, and it names the
  kinds apart. For a ticker with more than 3 ranges of one kind, it gives only the number of days, the first and the
  last one. It also names a ticker whose range starts on the day after such days: that first day has no total return. A
  ticker with no day left gives no bars and the warning. After the correction or the proof, the values come back. A
  history can thus start late, end early or have a hole. The first bar after a hole has no returns. When the table
  cannot be read, the call raises.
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
  volume x split_factor, rounded to a whole number. Do not multiply by split_factor: it is in the price already.
- The returns are fractions (0.01 is 1 %) with 10 decimals, from the close of the stored bar before, also when that bar
  is before start. price_return is close / that close - 1. dividend_return is the dividends of the day / that close, and
  total_return = price_return + dividend_return. dividend_return is not always a cash dividend: FMP also gives the value
  of some spin-offs as a dividend. The first stored bar of a ticker has no returns.
- The dividends come from 2 sources: FMP's dividend-adjusted close and its list of dividends (market.dividends). When
  the 2 agree inside the rounding of the closes, dividend_return is the listed amount. When they do not agree, the
  dividend-adjusted close counts, because it also has the corrections of the main repo: a step inside the rounding is
  then no dividend, and dividend_return is 0. FMP rounds its closes to a cent, before a later reverse split. Thus after
  1 for 10, a cent is 10 cents in the split-adjusted price.
- adjusted_close is close less the later dividends: FMP's dividend-adjusted close, with 12 digits. After each new
  dividend, all the older values change: do not mix values from calls on different days. It is None on the days whose
  total return did not pass our checks, and on the days with a dividend that FMP takes back within 3 trading days. A
  false step that stays makes all the older values wrong by its size.
- The return of a period is the product of (1 + total_return) of its days, less 1. This is right only when no day of the
  period is None: a product that skips a day has its price move missing too. The change of adjusted_close from the first
  to the last day needs only these 2 days. The 2 results differ a little: adjusted_close has the rounding of FMP, and it
  puts a dividend into the stock again at another price (the close before less the dividend). After a very large
  dividend, the difference can be some percent.
- split_factor is relative to the newest stored bar. It is 1 there, but not for a ticker with an open split fault. After
  each new split, FMP changes all the older bars, and the re-sync stores them: each older price and volume of stock() is
  then another number. The returns do not change with a new split or dividend, only a little by the rounding. In one
  call, all the prices have the same base. Do not mix prices from calls on different days.
- split_factor and the returns come from the FMP price series and the corrections above, not from market.stock_splits or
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
  - The checks do not find each error. A wrong value that is not in market.price_holds stays in the rows, also a known
    small one.
  - FMP makes the dividend-adjusted close from its own dividend list. When an amount in that list is wrong or missing,
    or FMP does not take it, dividend_return and total_return of that day are wrong, and adjusted_close of all the older
    days. The returns of the other days do not change. For some tickers, the change of adjusted_close over many years
    differs from the listed dividends by more than 5 %. This does not say which side is wrong: after a correction of the
    main repo, the list still has the wrong amount. An amount that is wrong in the list and in the return does not show.
  - Of the listed dividends of the last 10 years, 99.7 % agree with the dividend-adjusted close, and 99.5 % since 1990
    (2026-12-29). Of the others, most give a dividend_return of 0: the list is wrong, or FMP did not take the dividend.
  - Some tickers have no adjusted_close, dividend_return and total_return for years, because their total return did not
    pass our checks. For a few of them, this is so until the newest day. Read the warning.
  - A dividend cannot be below 0. Where FMP's prices show one, one of its closes is wrong, and dividend_return and
    total_return are None on that day. Where they show a dividend and take it back within 3 trading days, the 2 returns
    are None on these days and on the day after. One warning gives the number of these days for each ticker. Many
    tickers have such days, mostly in their old years. A real dividend is almost never lost by this. Where the prices
    jump many times by about their rounding, a false dividend_return of less than 1 % can stay. adjusted_close is None
    only on a day that is taken back. The price of such a day stays, and it can be wrong too, and price_return with it.
    A longer fault loses only the day on which it ends: a false dividend at its start stays, and also one in the newest
    days. On at least one day, the bars of a group of tickers are probably of only a part of the day: the volume is much
    too small, and the close can be wrong.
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
    ratio is in the price of stock() two times. The cases that did not pass our checks are left out. The search went
    through all listed splits since 1990. Of the falls of more than about 14 %, the rises of more than about 30 %, the
    steps near a split ratio and the jumps of one to ten days, only the most suspicious ones were read, and most of
    those with a large volume were not. It did not cover smaller steps, or a wrong price with no step: more cases are
    possible.
  - On some split days, the price does not move as the ratio in FMP's list says, for example when a part of the company
    became a separate company (a spin-off). Then price_return and total_return of that day can be false by a large
    amount, and all the older prices and volumes are on a wrong level. Only the days that did not pass our checks are
    left out, often with all the older days. On the other days the move can be real, and stock() does not mark them.
  - The original price of some days is wrong, with a split-adjusted price that is right for a return. For some tickers,
    the value of a spin-off is in the stored price and not in split_factor: the older prices are lower than traded, and
    the original price cannot be calculated. The volume of such days can be wrong too.
  - The bar of a day with no trade can be wrong. Do not use a bar with volume 0 as a price at which someone traded.
  - Some split days are not decided: the total return or the price can have a false step there.
  - Some old prices have a short jump of one or a few days, and then come back. Many of these prices are real, and some
    are wrong. Only the bars that did not pass our checks are left out, and stock() does not mark the others.
  - The volume is not proved against a second source. Some old volumes are wrong.
- With a quote, open and close are the split-adjusted prices times forex(currency, quote) that day, or the close of the
  latest earlier rate when that day has none, for at most 7 days; quote_date names the rate's day. high and low are None
  (the rate of their moment is not known), volume and split_factor do not change. The returns are from the converted
  closes; with no rate on one of the two days, they are None. A bar already in quote is not converted. A bar before the
  first rate of the pair, or with no rate in the 7 days up to it, stays in the result with no prices, and the call gives
  a warning: no old rate is carried.
"""
from __future__ import annotations

import datetime as dt
from collections import Counter
from decimal import Context, Decimal
from itertools import groupby

from arora_data import _fxconv, forex
from arora_data._readers import _check_range, _read, _ticker, _tickers, _warn
from arora_data.catalog import _Row
from arora_data.dates import today_et

# shortcut: region 'us' is the only partition; add a region argument when the main repo loads a second region.
# held: the bar is on a day of market.price_holds. 'return': only the total return did not pass; 'all': more.
# before_step: the factor has one wrong step at the end of these days. Thus their returns are right, not their level.
# range_agg joins the ranges of one part. Thus 2 'step' rows of a ticker that overlap or meet hide only the last wrong
# step: each earlier one needs its own 'return' row of one day.
# listed, adj_listed: the dividend of that ex-date in market.dividends (at most one row: ticker and ex_date are unique).
# One query for both, thus the bars and the warning always agree. A range holds bad_from but not first_good_day; with
# no bad_from it holds all the older days.
# 10 more days on each side: _hold_short_faults() compares a day with the days around it. A ticker with no bar in the 10
# days before start gives its last bar before them: thus the first day of the range has its return.
_STOCK_SQL = """
SELECT bars.*, d.dividend AS listed, coalesce(d.adj_dividend, d.dividend) AS adj_listed,
       coalesce(date <@ step_days, false) AS before_step,
       CASE WHEN date <@ all_days THEN 'all' WHEN date <@ return_days THEN 'return' END AS held
  FROM (SELECT ticker, date, open, high, low, close, volume, split_factor, total_return_factor, currency
          FROM market.daily_prices
         WHERE ticker = ANY($1) AND region = 'us' AND date >= $2::date - 10 AND date <= $3::date + 10
         UNION ALL
        SELECT older.* FROM (SELECT DISTINCT unnest($1::text[]) AS ticker) AS k
         CROSS JOIN LATERAL (
               SELECT ticker, date, open, high, low, close, volume, split_factor, total_return_factor, currency
                 FROM market.daily_prices p
                WHERE p.ticker = k.ticker AND p.region = 'us' AND p.date < $2::date - 10
                ORDER BY p.date DESC LIMIT 1) AS older
         WHERE NOT EXISTS (SELECT 1 FROM market.daily_prices n WHERE n.ticker = k.ticker AND n.region = 'us'
                              AND n.date >= $2::date - 10 AND n.date < $2::date)) AS bars
  LEFT JOIN market.dividends d ON d.ticker = bars.ticker AND d.ex_date = date
  LEFT JOIN (SELECT ticker,
                    range_agg(daterange(bad_from, first_good_day))
                      FILTER (WHERE part NOT IN ('return', 'step')) AS all_days,
                    range_agg(daterange(bad_from, first_good_day)) FILTER (WHERE part = 'return') AS return_days,
                    range_agg(daterange(bad_from, first_good_day)) FILTER (WHERE part = 'step') AS step_days
               FROM market.price_holds WHERE lifted_on IS NULL GROUP BY ticker) AS holds ON holds.ticker = bars.ticker
 ORDER BY ticker, date
"""

# Which of these tickers are stored at all? One index lookup each (LATERAL with LIMIT 1), only for those with no bar.
_KNOWN_SQL = """
SELECT k.ticker FROM unnest($1::text[]) AS k(ticker)
 CROSS JOIN LATERAL (SELECT 1 FROM market.daily_prices WHERE ticker = k.ticker AND region = 'us' LIMIT 1) AS stored
"""


# A total_return_factor that leaves its level and comes back is wrong: after a real dividend, it stays at its new level.
_LONGEST = 3  # trading days away from the level
_AROUND = dt.timedelta(days=10)  # the same as in _STOCK_SQL: start and end almost never change a day
_HALF_CENT = Decimal("0.005")
_PLACES = 10  # decimals of a return
_MOST_RANGES = 3  # of one ticker in the warning, each with its dates; with more, only the number of days
_HELD = {"all", "return"}  # the holds of market.price_holds that take the returns of a day

_PRICES = ("open", "high", "low", "close")
_shares = Context(prec=forex.SIG_DIGITS).divide  # 28 digits of a small volume do not fit in a column of to_df()


class StockBar(_Row):
    """One trading day of one stock, adjusted for splits. Original price = price / split_factor. The returns are from
    the close of the stored bar before, as a fraction (0.01 is 1 %): price_return + dividend_return = total_return.
    quote is None when the prices are in currency."""

    ticker: str
    date: dt.date
    open: Decimal | None
    high: Decimal | None
    low: Decimal | None
    close: Decimal | None
    adjusted_close: Decimal | None
    volume: Decimal | None
    price_return: Decimal | None
    dividend_return: Decimal | None
    total_return: Decimal | None
    split_factor: Decimal
    currency: str
    quote: str | None
    quote_date: dt.date | None


def _apart(a: dict, b: dict, ratio: Decimal | int = 1) -> bool:
    """Is the factor of a / the factor of b apart from ratio by more than the rounding of FMP's closes? FMP rounds to a
    cent before a later reverse split: after 1 for 10, a cent is 10 cents in the split-adjusted price."""
    rounding = Decimal(0)
    for bar in (a, b):
        close, half = bar["close"] * bar["split_factor"], _HALF_CENT * max(1, bar["split_factor"])
        rounding += half / close + half / (close * bar["total_return_factor"])
    return abs(a["total_return_factor"] / b["total_return_factor"] / ratio - 1) > rounding


def _hold_short_faults(rows: list[dict]) -> None:
    """Sets held = 'short' on each day on which total_return_factor is away from its level for 1 to 3 trading days."""
    for _, group in groupby(rows, key=lambda r: r["ticker"]):
        bars = [b for b in group if not b["held"]]
        short = []
        for i, level in enumerate(bars):
            if i + 1 == len(bars) or level["total_return_factor"] == bars[i + 1]["total_return_factor"]:
                continue  # the usual case, without the slower _apart()
            for j in range(i + 1, min(i + _LONGEST + 2, len(bars))):
                if bars[j]["date"] - level["date"] > _AROUND:
                    break
                if not _apart(level, bars[j]):  # back on the level
                    # The days between are apart from level. They must be apart from the day after them too: with one
                    # real dividend, a day has the level of one of its two sides.
                    short += [(level, k) for k in range(i + 1, j) if _apart(bars[j], bars[k])]
                    break
        for level, k in short:
            bar = bars[k]
            # When the factor jumps up and down, also a good day is between two equal days: the usual level is right.
            # On a tie, no return is safer than a wrong one.
            near = [b for b in bars[max(0, k - _AROUND.days):k + _AROUND.days + 1]
                    if abs(b["date"] - bar["date"]) <= _AROUND]
            if sum(not _apart(b, level) for b in near) >= sum(not _apart(b, bar) for b in near):
                bar["held"] = "short"


def _add_dividends(rows: list[dict]) -> None:
    """Sets on each bar: before, the stored bar before it (None when that bar is left out); dividend, the dividends of
    the day in the split-adjusted price (None when they are not known); fault, when they are None because of the rules
    in this file and not of market.price_holds; after_hold, when they are None because of the days before it in
    market.price_holds."""
    for _, group in groupby(rows, key=lambda r: r["ticker"]):
        before: dict | None = None
        for bar in group:
            bar |= {"before": before, "dividend": None, "fault": False, "after_hold": False}
            if before and bar["held"] not in _HELD:
                if before["held"] in _HELD or before["before_step"] != bar["before_step"]:
                    bar["after_hold"] = not bar["before_step"]  # else it is the first day of the hold itself
                else:
                    bar["dividend"] = _dividend(before, bar)
                    bar["fault"] = bar["dividend"] is None
            if before and before["held"] == "all":
                bar["before"] = None
            before = bar


def _dividend(before: dict, bar: dict) -> Decimal | None:
    """The dividends of the day of bar in the split-adjusted price. FMP's factor changes by 1 - dividend / close
    before."""
    close = before["close"] * before["split_factor"]
    step = (1 - before["total_return_factor"] / bar["total_return_factor"]) * close
    if bar["listed"]:
        # The list has the amount as paid, and the amount with FMP's own list of splits in it. Each can be wrong.
        listed = min(bar["listed"] * bar["split_factor"], bar["adj_listed"], key=lambda paid: abs(paid - step))
        if 0 < listed < close and not _apart(before, bar, 1 - listed / close):
            return listed  # the list and the factor agree: the list has no rounding
    if "short" in {before["held"], bar["held"]}:
        return None
    if step == 0 or not _apart(before, bar):
        return Decimal(0)
    return None if step < 0 else step  # a dividend is not below 0


def _returns(close: Decimal | None, dividend: Decimal | None, before: Decimal | None) -> dict[str, Decimal | None]:
    """The 3 returns of a day from its close, its dividends and the close before it, all in one currency."""
    if close is None or not before:
        return dict.fromkeys(("price_return", "dividend_return", "total_return"))
    price = round(close / before - 1, _PLACES)
    paid = None if dividend is None else round(dividend / before, _PLACES)
    return {"price_return": price, "dividend_return": paid, "total_return": None if paid is None else price + paid}


def _apply_holds(rows: list[dict]) -> list[dict]:
    """The rows with no day held for 'all', and one warning that names the days of each kind of hold: at most
    _MOST_RANGES ranges for each ticker. A ticker can have hundreds of days with another fault: only their number."""
    good: list[dict] = []
    faults = Counter(r["ticker"] for r in rows if r["fault"])
    days: dict[str, list[str]] = {"all": [], "return": [], "step": [], "fault": [
        f"{ticker} ({n} day{'s' * (n > 1)})" for ticker, n in faults.items()]}
    first_day = {r["ticker"]: r for r in reversed(rows)}  # the days before it are not in rows
    days["after"] = [f"{ticker} {r['date']}" for ticker, r in sorted(first_day.items()) if r["after_hold"]]
    ranges: dict[tuple[str, str], list[list[dict]]] = {}
    for (ticker, held), run in groupby(
            rows, key=lambda r: (r["ticker"], r["held"] or ("step" if r["before_step"] else ""))):
        bars = list(run)
        if held in days:
            ranges.setdefault((held, ticker), []).append(bars)
        if held != "all":
            good += bars
    for (held, ticker), runs in ranges.items():
        spans = [(b[0]["date"], b[-1]["date"], f"{len(b)} day{'s' * (len(b) > 1)}") for b in runs]
        if len(runs) > _MOST_RANGES:
            days[held].append(f"{ticker} {sum(map(len, runs))} days between {spans[0][0]} and {spans[-1][1]}")
        else:
            days[held] += [f"{ticker} {first} to {last} ({count})" for first, last, count in spans]
    texts = {"all": "leaves out days with a price or a split_factor that did not pass our checks",
             "return": "gives no adjusted_close, dividend_return and total_return on days where they did not pass our "
                       "checks, and no dividend_return and total_return on the day after",
             "step": "gives no adjusted_close on days before a dividend that did not pass our checks, and no "
                     "dividend_return and total_return where such days start and on the day after them",
             "fault": "gives no dividend_return and total_return on days where FMP's prices show a dividend below 0, "
                      "or one that they take back within 3 trading days",
             "after": "gives no total_return on a first day of the range that comes after days that did not pass our "
                      "checks"}
    if named := [f"{texts[k]}: {', '.join(v)}" for k, v in days.items() if v]:
        _warn(f"stock() {'; it '.join(named)}", stacklevel=3)
    return good


def _split_adjusted(bar: dict) -> dict:
    """The stored bar with its prices x split_factor and its volume / split_factor."""
    factor, volume = bar["split_factor"], bar["volume"]
    if volume is not None:
        volume = _shares(Decimal(volume), factor) + 0  # + 0 writes 1E+6 as 1000000
    return {**bar, **{p: bar[p] * factor for p in _PRICES}, "volume": volume}


def _in_quote(bar: dict, quote: str | None, rate: dict) -> dict:
    """The stored bar adjusted for splits, with its prices in quote: open and close are None on a day with no rate. rate
    has the lookup of _fxconv.rates() for each currency."""
    bar = {**_split_adjusted(bar), "quote": quote, "quote_date": None}
    if quote in {None, bar["currency"]}:
        return bar
    bar |= {"high": None, "low": None}
    if (got := rate[bar["currency"]](bar["date"])) is None:
        return bar | {"open": None, "close": None}
    rate_open, rate_close, day = got
    if bar["dividend"]:
        bar["dividend"] = _fxconv.times(bar["dividend"], rate_close)
    return bar | {"open": _fxconv.times(bar["open"], rate_open), "close": _fxconv.times(bar["close"], rate_close),
                  "quote_date": day}


async def stock(ticker: str | list[str], start: dt.date, end: dt.date | None = None, quote: str | None = None
                ) -> list[StockBar]:
    """Daily bars of one or more stocks from start to end (default: today in US/Eastern), oldest first. Source: FMP.

    ticker is the FMP ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). The prices and
    the volume are adjusted for splits, relative to the newest bar: all the older prices change after each new split.
    Divide a price by split_factor for the original price, as traded on that day.
    adjusted_close is the close less the later dividends: it changes on all the older days after each new dividend.
    price_return, dividend_return and total_return are fractions (0.01 is 1 %) from the close of the stored bar before,
    also on the first day of the range.
    A ticker that market.daily_prices does not hold raises ValueError. A stored ticker with no bar in the range gives
    [].
    Days with a price or a split_factor that did not pass our checks are left out. When only the total return did not
    pass, the bar stays, and adjusted_close, dividend_return and total_return are None. The 2 returns are also None
    where FMP's prices show a dividend below 0, or one that they take back within 3 trading days. One warning names the
    days of the first two kinds and the number of the others. The checks do not find each error: read the known limits
    above.

    ticker can also be a list of tickers: one query reads them all, much faster than one call for each. The result is
    one flat list, sorted by ticker and then by date. A ticker of the list that the table does not hold gives no bars,
    and the call gives one warning that names each such ticker; when the table holds none of them, it raises ValueError.
    Another collection (a tuple, a set, a table column) raises TypeError.
    A read stops after 5 seconds with an error: ask in parts for the full history of hundreds of
    tickers. One day of all the tickers together needs almost these 5 seconds: ask for them in 2 parts.

    quote is None (the prices are in currency) or a currency that forex() can price, for example "EUR" (any case): then
    open, close and adjusted_close are in quote, and high and low are None. A bar with no rate in the 7 days up to it
    has no prices (a warning).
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
    _hold_short_faults(rows)
    _add_dividends(rows)
    rows = _apply_holds([r for r in rows if start <= r["date"] <= end])
    read = [b for r in rows for b in (r["before"], r) if b]
    fx = {} if quote is None or not read else await _fxconv.read_rates(
        {b["currency"] for b in read}, quote, min(b["date"] for b in read), end)
    rate = {currency: _fxconv.rates(bars) for currency, bars in fx.items()}
    bars, early = [], []
    for r in rows:
        bar, before = _in_quote(r, quote, rate), r["before"] and _in_quote(r["before"], quote, rate)
        if bar["close"] is None:  # before the first rate, or after a gap of more than 7 days: the bar has no prices
            early.append(r["ticker"])
        factor = None if r["held"] or r["before_step"] else r["total_return_factor"]
        bar["adjusted_close"] = None if bar["close"] is None or not factor else _fxconv.times(bar["close"], factor)
        bar |= _returns(bar["close"], bar["dividend"], before["close"] if before else None)
        bars.append(StockBar(**{k: v for k, v in bar.items() if k in StockBar.model_fields}))
    if early:
        _warn(f"{len(early)} bars of {', '.join(dict.fromkeys(early))} have no {quote} rate in the "
              f"{_fxconv.MAX_CARRY.days} days up to their date: they have no prices", stacklevel=2)
    return bars
