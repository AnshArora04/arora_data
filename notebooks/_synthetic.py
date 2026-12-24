"""Synthetic stand-ins for the FMP tables and the ICI table, so their notebooks can be published without the licensed
data of FMP and ICI.

use() points forex(), commodities(), crypto(), index(), usa_treasury() and usa_treasury_curve() at made-up data, and the
notebooks' list_series() at the made-up symbols. Every price is a seeded random walk per symbol that stays near 100
(1 for a currency pair), so a value is the same on every call. Calendars are weekdays (forex also skips Jan 1 and Dec 25),
and every day for crypto. Treasury yields are a made-up Nelson-Siegel curve whose tenors start and pause on
Treasury's public dates. use() also points usa_ici() and usa_ici_series() at made-up weekly money market fund assets, with
the ids, the names and the sums of indicators.ici: a seeded random walk for each of the 4 fund categories of the
institutional and the retail block, on Wednesdays, far below the real fund assets. Nothing here is FMP or ICI data,
and only the functions' inputs are replaced: their code runs unchanged.

use_fred() is for the FRED notebook. The owners of 27 FRED series hold their copyright (FRED_COPYRIGHTED), and the
other FRED series are in the public domain. use_fred() points fred() at a made-up USREC (a 0/1 monthly flag), and a
read of the other 26 raises. Every other FRED read stays real, from prod.

use_damodaran() is for the sovereign_rating and sovereign_spread notebooks. Damodaran's file repeats Moody's ratings
and PRS Group scores: the Moody's terms forbid the republication of its ratings, and PRS sells its scores. Thus
use_damodaran() gives made-up moodys_rating and prs_score values. His own values (basis, spreads, premiums and the CDS
columns) stay real, from prod.

Start Jupyter with ARORA_REAL_DATA=1 to read prod instead. use() prints which data a run used, and
tests/test_notebooks_offline.py fails if a notebook is saved after a real-data run, so FMP, ICI and copyrighted
FRED data isn't committed.
"""
from __future__ import annotations

import datetime as dt
import math
import os
import random
import warnings
from bisect import bisect_left, bisect_right
from decimal import Decimal
from functools import cache, lru_cache

from arora_data import _damodaran, _db, _readers, catalog, crypto, forex, usa_ici, index, sync, usa_treasury
from arora_data.commodities import COMMODITIES
from arora_data.dates import today_et

D = dt.date
_FIRST: dict[str, D] = {"forex.prices": D(1999, 1, 4), "commodities.prices": D(1970, 1, 2),
                        "crypto.prices": D(2017, 1, 1), "equity_indexes.prices": D(1990, 1, 2),
                        "indicators.ici": D(2025, 1, 1), "macro.observations": D(1854, 12, 1)}
_EARLIER = {"crypto.prices": {"BTCUSD": D(2010, 7, 17)}, "equity_indexes.prices": {"^GSPC": D(1928, 1, 3),
                                                                                    "^DJI": D(1928, 1, 3)}}
_EUR_STYLE = {"EUR", "GBP", "AUD", "NZD"}  # quoted as XXXUSD, the others as USDXXX
_CURRENCIES = sorted({c for _, c in index.INDEXES.values() if c and c != "USD"}
                     | {"EUR", "GBP", "JPY", "CAD", "CHF", "INR", "BRL", "CNY", "KWD", "LBP"})
PAIRS = {f"{c}USD" if c in _EUR_STYLE else f"USD{c}" for c in _CURRENCIES}
_SYMBOLS = {"forex.prices": PAIRS, "commodities.prices": {s for s, _, _ in COMMODITIES.values()},
            "crypto.prices": {f"{c}USD" for c in crypto.NAMES}, "equity_indexes.prices": set(index.INDEXES)}


def _trades(table: str, day: D) -> bool:
    if table == "crypto.prices":
        return True
    if table == "forex.prices" and (day.month, day.day) in ((1, 1), (12, 25)):
        return False
    return day.weekday() < 5


def _days(table: str, first: D) -> list[D]:
    n = (today_et() - first).days + 1
    return [d for d in (first + dt.timedelta(i) for i in range(n)) if _trades(table, d)]


def _dec(x: float) -> Decimal:
    return Decimal(f"{x:.6f}")


@lru_cache(maxsize=None)
def _walk(table: str, symbol: str) -> tuple[list[D], list[tuple[float, float, float, float, int]]]:
    days = _days(table, _EARLIER.get(table, {}).get(symbol, _FIRST[table]))
    rng = random.Random(f"{table}/{symbol}")
    base, vol = (1.0, 0.005) if table == "forex.prices" else (100.0, 0.012)
    x, bars = 0.0, []  # x is log(level / base), pulled back toward 0 so prices stay near base
    for _ in days:
        open_ = base * math.exp(x + rng.gauss(0, vol / 4))
        x = x * 0.998 + rng.gauss(0, vol)
        level = base * math.exp(x)
        high = max(open_, level) * (1 + abs(rng.gauss(0, vol / 2)))
        low = min(open_, level) * (1 - abs(rng.gauss(0, vol / 2)))
        bars.append((open_, high, low, level, rng.randint(1_000, 9_999)))
    return days, bars


async def _read_prices(table: str, symbol: str, start: D, end: D) -> list[_readers.PriceBar]:
    _readers._check_range(start, end)
    if symbol not in _SYMBOLS[table]:
        return []
    days, bars = _walk(table, symbol)
    lo, hi = bisect_left(days, start), bisect_right(days, end)
    currency = ("USX" if symbol.endswith("USX") else "USD") if table == "commodities.prices" else None
    return [_readers.PriceBar(date=d, open=_dec(o), high=_dec(h), low=_dec(lw), close=_dec(c), volume=v,
                              vwap=None if currency else _dec((h + lw + c) / 3), currency=currency)
            for d, (o, h, lw, c, v) in zip(days[lo:hi], bars[lo:hi])]


@lru_cache(maxsize=None)
def _curve() -> tuple[list[D], list[dict]]:
    days = _days("equity_indexes.prices", D(1990, 1, 2))
    rng = random.Random("macro.treasury_rates")
    b0, b1, b2 = 5.0, -1.5, 1.0
    rows = []
    for d in days:
        b0 += 0.002 * (5.0 - b0) + rng.gauss(0, 0.03)
        b1 += 0.002 * (-1.5 - b1) + rng.gauss(0, 0.03)
        b2 += 0.002 * (1.0 - b2) + rng.gauss(0, 0.03)
        row = {"date": d}
        for tenor, column in usa_treasury.TENORS.items():
            t = float(tenor[:-1]) / (12 if tenor.endswith("M") else 1)
            f1 = (1 - math.exp(-t / 2)) / (t / 2)
            y = max(0.01, b0 + b1 * f1 + b2 * (f1 - math.exp(-t / 2)))
            row[column] = Decimal(f"{y:.2f}")
        # Treasury's own history: these tenors start or pause on these dates, and 2010-10-11 has no values.
        for column, absent in [("month1", d < D(2001, 7, 31)), ("month2", d < D(2018, 10, 16)),
                               ("year20", d < D(1993, 10, 1)), ("year30", D(2002, 2, 15) < d < D(2006, 2, 9)),
                               *((c, d == D(2010, 10, 11)) for c in usa_treasury.TENORS.values())]:
            if absent:
                row[column] = None
        rows.append(row)
    return days, rows


async def _treasury_rows(start: D, end: D) -> list[dict]:
    days, rows = _curve()
    return rows[bisect_left(days, start):bisect_right(days, end)]


def _list_series(schema: str, table: str) -> list[catalog.SeriesInfo]:
    name = f"{schema}.{table}"
    return [catalog.SeriesInfo(key=s, dataset=None, description=None, latest_date=_walk(name, s)[0][-1])
            for s in sorted(_SYMBOLS[name])]


_WEDNESDAY = 2  # the usual last day of an ICI week
_ICI_BLOCKS = {"all": "All funds", "institutional": "Institutional", "retail": "Retail"}
_ICI_PARTS = {"tax_exempt": "Tax-exempt", "government_treasury_repo": "Government — Treasury & Repo",
              "government_treasury_agency": "Government — Treasury & Agency", "prime": "Prime"}
_ICI_NAMES = {**_ICI_PARTS, "government": "Government (total)", "total": "Total"}


def _add(*columns: list[int]) -> list[int]:
    return [sum(week) for week in zip(*columns, strict=True)]


@cache
def _ici() -> tuple[list[D], dict[str, list[int]]]:
    """Whole USD millions on each Wednesday, from the closes of _walk() times 50. ICI publishes a week 1 or 2 days
    after it ends."""
    weekdays = _days("indicators.ici", _FIRST["indicators.ici"])
    weeks = [i for i, d in enumerate(weekdays) if d.weekday() == _WEDNESDAY and d <= today_et() - dt.timedelta(days=2)]
    values: dict[str, list[int]] = {}
    for block in ("institutional", "retail"):
        for part in _ICI_PARTS:
            bars = _walk("indicators.ici", f"{block}.{part}")[1]
            values[f"{block}.{part}"] = [round(bars[i][3] * 50) for i in weeks]
        values[f"{block}.government"] = _add(values[f"{block}.government_treasury_repo"],
                                             values[f"{block}.government_treasury_agency"])
        values[f"{block}.total"] = _add(*(values[f"{block}.{c}"] for c in ("tax_exempt", "government", "prime")))
    for category in _ICI_NAMES:
        values[f"all.{category}"] = _add(values[f"institutional.{category}"], values[f"retail.{category}"])
    return [weekdays[i] for i in weeks], values


async def _ici_stored() -> list[dict]:
    days, values = _ici()
    rows = []
    for key in sorted(values):
        block, _, category = key.partition(".")
        rows.append({"series_id": key, "dataset": "mmf_assets", "units": "USD millions", "frequency": "weekly",
                     "name": f"MMF total net assets — {_ICI_BLOCKS[block]} — {_ICI_NAMES[category]}",
                     "category": "Money Market Funds", "first_date": days[0], "latest_date": days[-1]})
    return rows


_READ_VALUES = _readers._read_values


async def _read_values(table: str, key: str, start: D, end: D, dataset: str | None = None) -> list[_readers.Value]:
    if table != "indicators.ici":
        return await _READ_VALUES(table, key, start, end, dataset)  # this reaches _db._pool, which raises
    _readers._check_range(start, end)
    days, values = _ici()
    if dataset != "mmf_assets" or key not in values:
        return []
    return [_readers.Value(date=d, value=Decimal(v), units="USD millions", frequency="weekly")
            for d, v in zip(days, values[key], strict=True) if start <= d <= end]


# The FRED series of the main repo's FRED_LICENSE that are "copyrighted: citation required" (24) or "copyrighted:
# pre-approval required" (3). shortcut: a copy of 2026-11-28 (branch feature/fred-add); update it when that list changes.
FRED_COPYRIGHTED = frozenset({
    "AAA", "ANFCI", "BAA", "BACTSAMFRBDAL", "CFNAI", "EXHOSLUSM495S", "GACDFSA066MSFRBPHI", "GACDISA066MSFRBNY",
    "GDPNOW", "MEDCPIM094SFRBCLE", "MICH", "MORTGAGE15US", "MORTGAGE30US", "NFCI", "PCETRIM12M159SFRBDAL",
    "RRPONTSYD", "SOFR", "STICKCPIM157SFRBATL", "STLFSI4", "T10YIE", "T5YIE", "TRMMEANCPIM094SFRBCLE", "UMCSENT",
    "USREC", "BAMLC0A0CM", "BAMLH0A0HYM2", "CSUSHPISA"})
_RECESSION_BELOW = 82  # a close of _walk() below this is a recession month: about 15% of the months


@cache
def _usrec() -> tuple[list[D], list[Decimal]]:
    """A made-up USREC: 1 for a recession month, else 0, dated at the month's start, to the month before this one."""
    days, bars = _walk("macro.observations", "USREC")
    this_month = today_et().replace(day=1)
    flags: dict[D, Decimal] = {}
    for d, bar in zip(days, bars, strict=True):
        month = d.replace(day=1)
        if month < this_month and month not in flags:
            flags[month] = Decimal(1 if bar[3] < _RECESSION_BELOW else 0)
    return list(flags), list(flags.values())


async def _fred_values(table: str, key: str, start: D, end: D, dataset: str | None = None) -> list[_readers.Value]:
    if table != "macro.observations" or key not in FRED_COPYRIGHTED:
        return await _READ_VALUES(table, key, start, end, dataset)  # public domain: the real values
    if key != "USREC":
        raise RuntimeError(f"{key} is a copyrighted FRED series with no synthetic stand-in: add one to _synthetic.py")
    _readers._check_range(start, end)
    months, flags = _usrec()
    return [_readers.Value(date=m, value=f, units="+1 or 0", frequency="monthly")
            for m, f in zip(months, flags, strict=True) if start <= m <= end]


# Moody's scale, best to worst: the made-up ratings use its names.
_MOODYS = ("Aaa", "Aa1", "Aa2", "Aa3", "A1", "A2", "A3", "Baa1", "Baa2", "Baa3", "Ba1", "Ba2", "Ba3", "B1", "B2", "B3",
           "Caa1", "Caa2", "Caa3", "Ca", "C")
_FETCH_ROWS = _damodaran._fetch_rows


def _made_up(country: str, edition: D) -> tuple[str, Decimal]:
    """A made-up rating and PRS score (40 to 90, in steps of 0.25) for country: the same in most editions, and one
    notch or one point away in about 1 edition in 10."""
    base = random.Random(f"damodaran/{country}")  # noqa: S311 - made-up data, not a secret
    notch, score = base.randrange(len(_MOODYS)), base.randrange(164, 357)
    move = random.Random(f"damodaran/{country}/{edition}").choice([0] * 18 + [-1, 1])  # noqa: S311
    notch = min(max(notch + move, 0), len(_MOODYS) - 1)
    return _MOODYS[notch], (Decimal(score + 4 * move) / 4).quantize(Decimal("0.01"))


async def _damodaran_rows(edition_date: D, revision: int) -> list[_damodaran._CountryRisk]:
    """The real rows of the edition, with a made-up moodys_rating where basis is 'rating' and a made-up prs_score where
    basis is 'prs', as in the real rows. A made-up value never equals the real one, thus no output shows a real value."""
    rows = []
    for r in await _FETCH_ROWS(edition_date, revision):
        rating, score = _made_up(r.entity_code, edition_date)
        if rating == r.moodys_rating:
            rating = _MOODYS[(_MOODYS.index(rating) + 1) % len(_MOODYS)]
        if score == r.prs_score:
            score -= Decimal("0.25")
        rows.append(r.model_copy(update={"moodys_rating": rating if r.basis == "rating" else None,
                                         "prs_score": score if r.basis == "prs" else None}))
    return rows


SYNTHETIC = "Data: synthetic"
SYNTHETIC_FRED = "Data: real, except synthetic values for the copyrighted FRED series"
REAL_FRED = "Data: real, from prod. Don't commit these outputs: the copyrighted FRED series can't be published."
SYNTHETIC_DAMODARAN = "Data: real, except synthetic Moody's ratings and PRS scores"
REAL_DAMODARAN = "Data: real, from prod. Don't commit these outputs: Moody's ratings and PRS scores can't be published."
REAL = "Data: real, from prod. Don't commit these outputs: the data of FMP and ICI can't be published."


def use() -> None:
    """Point the FMP and ICI functions at the synthetic data, unless ARORA_REAL_DATA=1, and print which data is in use.
    Warnings print without the file path they come from either way."""
    warnings.formatwarning = lambda message, category, *_, **__: f"{category.__name__}: {message}\n"
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL)
        return

    async def stored(table):
        return set(_SYMBOLS[table])

    async def no_database():
        raise RuntimeError("synthetic data has no database: this reads something _synthetic.py doesn't replace")

    # Every connection goes through _db._pool, so a read not replaced below fails here instead of showing real data.
    _db._pool = no_database
    forex._stored = lambda: stored("forex.prices")
    crypto._symbols = lambda: stored("crypto.prices")
    index._symbols = lambda: stored("equity_indexes.prices")
    _readers._read_prices = _read_prices
    _readers._read_values = _read_values
    usa_ici._stored = _ici_stored
    usa_treasury._rows = _treasury_rows
    sync.list_series = _list_series
    print(SYNTHETIC)


def use_fred() -> None:
    """Point fred() at made-up values for the copyrighted FRED series, unless ARORA_REAL_DATA=1, and print which data
    is in use. The public-domain series stay real."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL_FRED)
        return
    _readers._read_values = _fred_values
    print(SYNTHETIC_FRED)


def use_damodaran() -> None:
    """Point the Damodaran functions at made-up Moody's ratings and PRS scores, unless ARORA_REAL_DATA=1, and print
    which data is in use. His own values stay real."""
    if os.environ.get("ARORA_REAL_DATA") == "1":
        print(REAL_DAMODARAN)
        return
    _damodaran._fetch_rows = _damodaran_rows
    print(SYNTHETIC_DAMODARAN)
