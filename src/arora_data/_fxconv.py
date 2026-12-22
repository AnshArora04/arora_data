"""The currency conversion that the price functions share: the forex reads for a quote, and the rate of each day.

Private. commodities(), crypto(), index() and stock() build their own rows (unit, volume_usd, currency) from the rates.
The functions whose rows have a currency and one day each use in_quote().

A rate is forex(currency, quote) of the day, or the close of the latest earlier bar when the day has no bar (the carry
rule), for at most MAX_CARRY (7 days, operator decision of 2026-12-20: a pair can have a hole of more than a year).
After a longer gap the day has no rate.
"""
from __future__ import annotations

import asyncio
import bisect
import datetime as dt
import warnings
from collections.abc import Callable, Collection, Iterable
from decimal import Context, Decimal
from typing import NamedTuple

from arora_data import forex

_FIRST = dt.date(1900, 1, 1)  # before any stored rate
MAX_CARRY = dt.timedelta(days=7)  # the oldest rate that a day can carry
# The first days of a range carry a rate from before start: read at least MAX_CARRY before it.
FX_LOOKBACK = dt.timedelta(days=14)

ADDED = ("quote", "quote_date")  # the fields that in_quote() sets, not stored

times = Context(prec=forex.SIG_DIGITS).multiply  # the digits of forex(): a longer Decimal makes to_df() raise


def rates(fx: list[forex.FxBar], max_carry: dt.timedelta | None = MAX_CARRY
          ) -> Callable[[dt.date], tuple[Decimal, Decimal, dt.date] | None]:
    """lookup(day) -> (rate_open, rate_close, quote_date) from fx, oldest first. The bar of the day, else the close
    of the latest earlier bar for open and close alike. None before the first bar, or when the carry is longer than
    max_carry (None: no limit)."""
    days = [r.date for r in fx]

    def lookup(day: dt.date) -> tuple[Decimal, Decimal, dt.date] | None:
        i = bisect.bisect_right(days, day) - 1
        if i < 0:
            return None  # before the first rate: nothing to carry
        r = fx[i]
        if max_carry is not None and day - r.date > max_carry:
            return None
        # A carried rate is the close of the last day the pair traded, for open and close alike. A bar with no open
        # (a crossed pair can lack one) gives its close for both.
        return (r.open if r.date == day and r.open is not None else r.close), r.close, r.date

    return lookup


def no_rate(rows: list, quote: str | None) -> None:
    """One warning when rows (converted bars) hold a day with no rate in the MAX_CARRY days up to it."""
    if gaps := sum(r.close is None for r in rows):  # a stored row always has a close
        warnings.warn(f"{gaps} rows have no {quote} rate in the {MAX_CARRY.days} days up to their date: their open "
                      "and close are None", stacklevel=3)


async def check_quote(quote: str | None, stored: str) -> str | None:
    """quote in the form of forex() (upper case, no spaces at the ends); None stays None. Another value raises
    ValueError. Call it first, so a bad quote raises before the read of the rows. stored ends the message."""
    if quote is None:
        return None
    key = quote.strip().upper() if isinstance(quote, str) else quote
    if not isinstance(key, str) or key not in forex._currencies(await forex._stored()):
        raise ValueError(f"quote {key!r}: use a currency that forex() can price, or None for the stored {stored}")
    return key


class Amounts(NamedTuple):
    """The amounts of the rows of one function: which fields they are, and which fields hold their currency and day."""

    money: Collection[str]
    currency: str = "reported_currency"
    day: str = "date"
    until: str = "date"  # the words of the warning for day and money
    lost: str = "amounts"
    unknown: str = ""  # why a row can have no known currency, for its warning; "" raises for such a row


async def in_quote(rows: list[dict], quote: str, amounts: Amounts, what: str, stacklevel: int = 3) -> list[dict]:
    """rows with their amounts in quote, at the closing rate of their day, and with quote and quote_date set. A currency
    is never guessed: a row with none raises ValueError, or with amounts.unknown keeps its row with None amounts and
    the call gives one warning. A row already in quote stays as stored. A row with no rate (rates()) keeps its row with
    None amounts, and the call gives one warning about what. stacklevel points the warnings at the caller of the public
    function."""
    money, currency, day, until, lost, unknown = amounts
    known = [r for r in rows if r[currency] is not None]
    if missing := len(rows) - len(known):
        if not unknown:
            raise ValueError(f"{missing} {what} have no {currency}: leave quote out")
        warnings.warn(f"{missing} {what} {unknown}: their {lost} are None", stacklevel=stacklevel)
    days = [r[day] for r in known]
    fx = await read_rates({r[currency] for r in known}, quote, min(days), max(days)) if known else {}
    rate = {c: rates(bars) for c, bars in fx.items()}
    out, early = [], 0
    for r in rows:
        if r[currency] == quote:
            out.append({**r, "quote": quote, "quote_date": None})
            continue
        got = None if r[currency] is None else rate[r[currency]](r[day])
        if got is None:  # no currency, or no rate in the 7 days up to the day: the row stays, with no amounts
            early += r[currency] is not None
            out.append({**r, **dict.fromkeys(money), "quote": quote, "quote_date": None})
            continue
        _, close, on = got
        out.append({**r, **{f: None if r[f] is None else times(r[f], close) for f in money}, "quote": quote,
                    "quote_date": on})
    if early:
        warnings.warn(f"{early} {what} have no {quote} rate in the {MAX_CARRY.days} days up to their {until}: their "
                      f"{lost} are None", stacklevel=stacklevel)
    return out


async def usd_in_quote(rows: list[dict], quote: str, field: str, day: str, what: str) -> list[dict]:
    """in_quote() for one field in US dollars, for rows that have no field with its currency."""
    amounts = Amounts((field,), currency="_usd", day=day, until=day)
    out = await in_quote([{**r, "_usd": "USD"} for r in rows], quote, amounts, what, stacklevel=4)
    return [{k: v for k, v in r.items() if k != "_usd"} for r in out]


async def read_rates(currencies: Iterable[str], quote: str, start: dt.date, end: dt.date
                     ) -> dict[str, list[forex.FxBar]]:
    """forex(c, quote, start - FX_LOOKBACK, end) for each currency c other than quote, one read for each currency.
    A bad quote raises the ValueError of forex()."""
    need = sorted({c for c in currencies if c != quote})
    return dict(zip(need, await asyncio.gather(*(_window(c, quote, start, end) for c in need)), strict=True))


async def _window(currency: str, quote: str, start: dt.date, end: dt.date) -> list[forex.FxBar]:
    """The rates of the read window, with the latest older rate first when the window does not reach start. Thus a
    day in a hole (a gap) is not taken for a day before the first rate of the pair."""
    bars = await forex.forex(currency, quote, start - FX_LOOKBACK, end)
    if bars and bars[0].date <= start or start - FX_LOOKBACK <= _FIRST:  # no rate is older than _FIRST
        return bars
    # shortcut: this reads the older history of the pair (only for a window in a hole or before the first rate).
    older = await forex.forex(currency, quote, _FIRST, start - FX_LOOKBACK - dt.timedelta(days=1))
    return older[-1:] + bars  # only its existence matters: it is more than 14 days older than start
