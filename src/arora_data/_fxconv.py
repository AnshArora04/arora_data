"""The currency conversion that the price functions share: the forex reads for a quote, and the rate of each day.

Private: commodities(), crypto() and index() call it. Each function builds its own rows (unit, volume_usd,
currency); this module gives the rates only. A rate is forex(currency, quote) of the day, or the close of the
latest earlier bar when the day has no bar (the carry rule).
"""
from __future__ import annotations

import asyncio
import bisect
import datetime as dt
from collections.abc import Callable, Iterable
from decimal import Context, Decimal

from arora_data import forex

# shortcut: the first days of a range carry a rate only if one falls this close before start; widen it if a currency
# ever goes longer without a bar.
FX_LOOKBACK = dt.timedelta(days=14)

times = Context(prec=forex.SIG_DIGITS).multiply  # the digits of forex(): a longer Decimal makes to_df() raise


# shortcut: no caller passes max_carry yet, so a carry has no age limit (USDARS has a 428-day hole); the default
# for the callers is an operator decision.
def rates(fx: list[forex.FxBar], max_carry: dt.timedelta | None = None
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


async def read_rates(currencies: Iterable[str], quote: str, start: dt.date, end: dt.date
                     ) -> dict[str, list[forex.FxBar]]:
    """forex(c, quote, start - FX_LOOKBACK, end) for each currency c other than quote, one read for each currency.
    A bad quote raises the ValueError of forex()."""
    need = sorted({c for c in currencies if c != quote})
    return dict(zip(need, await asyncio.gather(*(forex.forex(c, quote, start - FX_LOOKBACK, end) for c in need)),
                    strict=True))
