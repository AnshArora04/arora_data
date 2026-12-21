"""Daily commodity prices in USD or any currency forex() can price. Source: FMP, via commodities.prices.

Each price is for one unit of the commodity (COMMODITIES, units from the CME, ICE and LME contract specs). Symbols
FMP quotes in US cents (currency USX) come back in dollars. A non-USD price is the USD price times
forex("USD", quote) that day, or the latest earlier rate when that day has none; quote_date names the rate's day.
A day with no rate in the 7 days up to it keeps its row
with no prices (open and close None) and the call gives a warning: no old rate is carried (USDARS has a hole of
428 days).
LB, GF, LE, OJ and CC are served from their change point only (EARLY_DATES): FMP's older bars of these are dated
1 day early (Monday to Thursday bars, rows on Monday holidays). A call that reaches before it gives a warning.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import warnings
from decimal import Decimal
from typing import Literal

from arora_data import _fxconv, _readers, forex as _fx
from arora_data.catalog import _Row
from arora_data.dates import today_et

ALL, USD = _fx.ALL, _fx.USD
_TABLE = "commodities.prices"
FX_LOOKBACK = _fxconv.FX_LOOKBACK  # tests/test_prod.py reads it here

# Root code: (stored symbol, what one price is for, name). Physical commodities only: the table's financial futures
# (ES, NQ, YM, RTY, ZB, ZN, ZF, ZT, ZQ, DX) and the micro gold and silver contracts (MGC, SIL), which close at the
# same price as GC and SI, are left out.
COMMODITIES: dict[str, tuple[str, str, str]] = {
    "BZ": ("BZUSD", "barrel", "brent crude"),
    "CL": ("CLUSD", "barrel", "wti crude"),
    "HO": ("HOUSD", "gallon", "heating oil"),
    "RB": ("RBUSD", "gallon", "rbob gasoline"),
    "NG": ("NGUSD", "MMBtu", "natural gas"),
    "GC": ("GCUSD", "troy oz", "gold"),
    "SI": ("SIUSD", "troy oz", "silver"),
    "PL": ("PLUSD", "troy oz", "platinum"),
    "PA": ("PAUSD", "troy oz", "palladium"),
    "HG": ("HGUSD", "lb", "copper"),
    "ALI": ("ALIUSD", "metric ton", "aluminum"),
    "ZC": ("ZCUSX", "bushel", "corn"),
    "ZS": ("ZSUSX", "bushel", "soybeans"),
    "ZO": ("ZOUSX", "bushel", "oats"),
    "KE": ("KEUSX", "bushel", "hard red winter wheat"),
    "ZL": ("ZLUSX", "lb", "soybean oil"),
    "ZM": ("ZMUSD", "short ton", "soybean meal"),
    "ZR": ("ZRUSD", "cwt", "rough rice"),
    "CC": ("CCUSD", "metric ton", "cocoa"),
    "KC": ("KCUSX", "lb", "coffee"),
    "SB": ("SBUSX", "lb", "sugar"),
    "CT": ("CTUSX", "lb", "cotton"),
    "OJ": ("OJUSX", "lb", "orange juice"),
    "LB": ("LBUSD", "1,000 board feet", "lumber"),
    "LE": ("LEUSX", "lb", "live cattle"),
    "GF": ("GFUSX", "lb", "feeder cattle"),
    "HE": ("HEUSX", "lb", "lean hogs"),
    "DC": ("DCUSD", "cwt", "class iii milk"),
}

# Other names a caller may use: alias -> root code. Words that could mean two commodities ("oil", "gas", "cattle")
# are left out. "crude" is WTI, as FMP names CLUSD "Crude Oil" and BZUSD "Brent Crude Oil".
ALIASES: dict[str, str] = {
    "crude": "CL", "crude oil": "CL", "wti": "CL",
    "brent": "BZ", "brent crude oil": "BZ",
    "natgas": "NG",
    "gasoline": "RB", "rbob": "RB",
    "aluminium": "ALI",
    "wheat": "KE", "kc wheat": "KE", "hrw wheat": "KE",
    "soybean": "ZS", "soyoil": "ZL", "soymeal": "ZM",
    "rice": "ZR",
    "sugar no. 11": "SB", "sugar 11": "SB",
    "hogs": "HE", "lean hog": "HE",
    "milk": "DC", "class 3 milk": "DC",
}

# Root code: the first date served. FMP dates the older bars 1 day early (Coverage CALENDAR_AUDIT.md C2, measured on
# prod 2026-12-21: Monday holiday rows up to 2023-05-29, Juneteenth and July 4 2023 rows, none on Labor Day 2023).
EARLY_DATES: dict[str, dt.date] = {code: dt.date(2023, 9, 5) for code in ("LB", "GF", "LE", "OJ", "CC")}

_BY_NAME = {name: code for code, (_, _, name) in COMMODITIES.items()} | ALIASES

Route = Literal["stored", "crossed"]


class CommodityBar(_Row):
    """One day of one commodity. A crossed bar has open and close only: the commodity and the rate peak at
    different moments, so high and low can't be converted. Volume counts contracts of the commodity, so it stays."""

    commodity: str
    name: str
    quote: str
    date: dt.date
    route: Route
    quote_date: dt.date | None
    open: Decimal | None
    high: Decimal | None
    low: Decimal | None
    close: Decimal | None
    volume: int | None
    unit: str


def _dollars(bar: _readers.PriceBar) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """The bar's open, high, low and close in dollars."""
    prices = (bar.open, bar.high, bar.low, bar.close)
    if bar.currency == USD:
        return prices
    if bar.currency != "USX":
        raise ValueError(f"unexpected currency {bar.currency!r} in {_TABLE}")
    return tuple(p / 100 for p in prices)


def _served(commodity: str, bars: list[_readers.PriceBar]) -> list[_readers.PriceBar]:
    """bars without those before the commodity's EARLY_DATES date, with 1 warning when it drops any."""
    first = EARLY_DATES.get(commodity)
    kept = bars if first is None else [b for b in bars if b.date >= first]
    if len(kept) < len(bars):
        warnings.warn(f"{commodity}: bars before {first} not served: dates 1 day early at the source", stacklevel=3)
    return kept


def _convert(commodity: str, quote: str, bars: list[_readers.PriceBar], fx: list[_fx.FxBar]) -> list[CommodityBar]:
    """One commodity's rows in quote. fx is forex("USD", quote) oldest first, empty for USD."""
    _, per, name = COMMODITIES[commodity]
    same = {"commodity": commodity, "name": name, "quote": quote, "unit": f"{quote} per {per}"}
    rate = _fxconv.rates(fx)
    rows = []
    for b in bars:
        open_, high, low, close = _dollars(b)
        if quote == USD:
            rows.append(CommodityBar(**same, date=b.date, route="stored", quote_date=None, open=open_, high=high,
                                     low=low, close=close, volume=b.volume))
            continue
        got = rate(b.date)
        if got is None and (not fx or b.date < fx[0].date):
            continue  # before the quote's first rate: nothing to carry
        rate_open, rate_close, quote_date = got or (None, None, None)  # a gap of more than 7 days: no prices
        rows.append(CommodityBar(**same, date=b.date, route="crossed", quote_date=quote_date,
                                 open=None if rate_open is None else _fxconv.times(open_, rate_open), high=None,
                                 low=None, close=None if rate_close is None else _fxconv.times(close, rate_close),
                                 volume=b.volume))
    return rows


async def commodities(base: str, start: dt.date, end: dt.date | None = None, quote: str = USD) -> list[CommodityBar]:
    """Daily prices of one commodity from start to end (default: today in US/Eastern), oldest first. Source: FMP.

    base is a root code, name or alias, such as "GC", "gold" or "crude" (any case), or "ALL" for every one of them,
    ordered by code then date. Each bar carries both.
    quote is "USD" (the stored price, with high and low) or any currency forex() can price: the USD price is then
    multiplied by forex("USD", quote), carrying the latest earlier rate over days the pair has no bar, for at most
    7 days (a later day keeps its row with open and close None, and a warning). Days before the pair's first rate are
    skipped. LB, GF, LE, OJ and CC start at their EARLY_DATES date: older bars are dated 1 day early at the source,
    so a call that reaches before it gets 1 warning. A bad code raises ValueError.
    """
    key = " ".join(base.split())
    base = _BY_NAME.get(key.lower(), key.upper())
    quote = quote.upper()
    end = end or today_et()
    _readers._check_range(start, end)
    if quote == ALL:
        raise ValueError('quote must be one currency: "ALL" is for base only')
    if base != ALL and base not in COMMODITIES:
        raise ValueError(f"{base} is not a served commodity: use a code, name or alias, such as GC, gold or crude")
    # forex first, so a bad quote raises before any commodity read starts.
    fx = (await _fxconv.read_rates([USD], quote, start, end)).get(USD, [])
    roots = sorted(COMMODITIES) if base == ALL else [base]
    # The pool caps how many of these reads run at once.
    read = await asyncio.gather(*(_readers._read_prices(_TABLE, COMMODITIES[c][0], start, end) for c in roots))
    rows = [row for c, bars in zip(roots, read, strict=True) for row in _convert(c, quote, _served(c, bars), fx)]
    _fxconv.no_rate(rows, quote)
    return rows
