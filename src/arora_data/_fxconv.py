"""The currency conversion that the price functions share: the forex reads for a quote, and the rate of each day.

Private: commodities(), crypto() and index() call it. Each function builds its own rows (unit, volume_usd, currency);
this module gives the rates only. A rate is forex(currency, quote) of the day, or the close of the latest earlier bar
when the day has no bar (the carry rule), for at most MAX_CARRY (7 days, operator decision of 2026-12-20: a pair can
have a hole of more than a year). After a longer gap the day has no rate.
"""
from __future__ import annotations

import asyncio
import bisect
import datetime as dt
import warnings
from collections.abc import Callable, Iterable
from decimal import Context, Decimal

from arora_data import forex

_FIRST = dt.date(1900, 1, 1)  # before any stored rate
MAX_CARRY = dt.timedelta(days=7)  # the oldest rate that a day can carry
# The first days of a range carry a rate from before start: read at least MAX_CARRY before it.
FX_LOOKBACK = dt.timedelta(days=14)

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
