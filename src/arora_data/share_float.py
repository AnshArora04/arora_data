"""The free float and the shares outstanding of a stock, one value for each date of an FMP read. Source: FMP (Financial
Modeling Prep), via reference.share_float.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-28: about 1.3M rows, one for each symbol and date. It is not only the platform's universe: the
main repo reads FMP's list of all symbols (about 48,000 each week, US and other exchanges, for example "5EA-DE"),
once a week since 2026-06. A few symbols have older single rows (the oldest date is 1999-04-20). The date is the date
that FMP gives for the value, not the date of the read.

A ticker can have holes of many weeks. Until 2026-12-19 the read stopped before the end of FMP's list, and the order of
the list changes. Of the 3,636 active US stocks, 1,972 have 24 to 29 rows, but about 1,470 have fewer than 15, and
1,527 have no row from 2026-10-17 to 2026-12-18. FMP gives no history, thus these weeks cannot be read again. Since
2026-12-20 the read takes the full list.

share_float() gives the rows as the table stores them, with one rule for a copied float:
- FMP can copy the float of one ticker onto another ticker of the same company. The sign: two tickers of one company
  have exactly the same float_shares, on any date, and their outstanding_shares are more than 2 times apart. The ticker
  whose float is closest to 100 % of its outstanding_shares keeps the float.
- The other ticker gets its last good value: float_shares and free_float_pct of its newest earlier row with a good
  float, also when that row is before start. A good float is above 0, has a percent, and no other ticker of the
  company has it on any date. The outstanding_shares of its row are also 2 times apart or less from those of the day
  to fill: a float from before a large split is not used. Each call gives a warning with the days and the date of the
  value. outstanding_shares is always the value of the day, thus free_float_pct then belongs to the older date, not to
  the outstanding_shares beside it. The value can be old: the rule has no limit for its age.
- With no good float before it, float_shares and free_float_pct are None, and each call gives a warning with the days.
- Any date: FMP can date a copy some days apart from the right value, or keep an old copy for months. When the other
  ticker has the float on more than one date, the rule takes the total of its nearest date (the older of two).
- The rule compares two tickers at a time: with 3 or more, two of them can keep the same float.
- Same company: the same CIK in reference.company_profiles. The other ticker must be active in reference.tickers and
  not an ETF: an old warrant can hold a copy of the right float, and the funds of one trust share a CIK.
- The rule does not catch a wrong float when the other ticker is not in the platform's list, does not have that
  float in any row, or has no CIK or another CIK, when the two totals are 2 times apart or less, or when the error of
  FMP is of another kind. FMP often gives a preferred share or a note the float and the total of the common stock.
- The result can change with time: when the ticker with the right float is not active any more, the copies of all the
  past dates come back in the other ticker. A new row can also show that an older float is a copy.
- The rule can empty the wrong ticker: when FMP copied the float of a stock onto a smaller active security of the
  company, the copy can be closer to 100 %. Then the stock has an older float, or none, on that date.

The values:
- free_float_pct is a percent (75.5 is 75.5 %), not a fraction.
- A free_float_pct of 0 means that FMP has no float, not that no share trades: ETFs (rows to October 2026), notes and
  preferred shares. For most ETFs it is None now.
- float_shares can be larger than outstanding_shares (789 rows of the active tickers on 2026-12-28).
- float_shares and outstanding_shares are numbers of shares. FMP can change them from one week to the next with no
  corporate action (for example a free float above 80 % in one week and below 1 % in the next). For a company with 2
  share classes, FMP can give one class the float of the other. The function corrects only the case of the rule above.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data._readers import _check_range, _read, _ticker, _warn
from arora_data.catalog import _Row
from arora_data.dates import today_et

# reference.share_float is large (about 1.3M rows): read it only through its unique index on (symbol, date).
_FLOAT_SQL = """
SELECT symbol AS ticker, date, free_float_pct, float_shares, outstanding_shares
  FROM reference.share_float
 WHERE symbol = ANY($1)
 ORDER BY date
"""

# The other active tickers of the company. No row for a ticker with no CIK. cik has no index: the read of the full
# table (about 4,400 rows) takes 3 to 4 ms on the server (2026-12-29).
_COMPANY_SQL = """
SELECT p.ticker FROM reference.company_profiles p JOIN reference.tickers t ON t.ticker = p.ticker
 WHERE p.cik = (SELECT cik FROM reference.company_profiles WHERE ticker = $1) AND p.cik <> ''
   AND p.ticker <> $1 AND t.is_active AND p.is_etf IS NOT TRUE
"""


class ShareFloat(_Row):
    """The free float and the shares outstanding of one ticker on one date. When the rule finds that FMP copied
    the float from another ticker of the company, free_float_pct and float_shares are the last good value of the ticker,
    or None when it has none (see the module text)."""

    ticker: str
    date: dt.date
    free_float_pct: Decimal | None
    float_shares: Decimal | None
    outstanding_shares: Decimal | None


def _far_apart(total: Decimal, other: Decimal) -> bool:
    return max(total, other) > 2 * min(total, other)


def _is_copy(row: dict, stored: list[dict]) -> bool:
    """True when row has the float of another ticker of the company, on any date (see the module text)."""
    shares, total = row["float_shares"], row["outstanding_shares"]
    if not (shares and total):
        return False
    # Of each ticker with this float: the days apart and the total. For the ticker itself, that is row: 0 days, its total.
    totals: dict[str, tuple[int, Decimal]] = {}
    for r in stored:
        days, other = abs((r["date"] - row["date"]).days), r["outstanding_shares"]
        if (r["float_shares"] == shares and other
                and (r["ticker"] not in totals or days < totals[r["ticker"]][0])):
            totals[r["ticker"]] = days, other
    return any(_far_apart(total, other) and abs(shares / total - 1) > abs(shares / other - 1)
               for _, other in totals.values())


async def share_float(ticker: str, start: dt.date | None = None, end: dt.date | None = None) -> list[ShareFloat]:
    """The free float and the shares outstanding of one ticker, from start (default: the first row) to end (default:
    today in US/Eastern), oldest first. Source: FMP. Weeks before 2026-12-20 can be missing. In place of a float that the
    rule finds as a copy from another ticker of the company, the row has the last good float of the ticker, or None when
    it has none. Each call then gives a warning (see the module text).

    ticker is an FMP symbol, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). A ticker that
    the table does not have raises ValueError. A ticker with no row from start to end gives an empty list.
    """
    end = end or today_et()
    start = start or dt.date.min
    _check_range(start, end)
    key = _ticker(ticker)
    others = [r["ticker"] for r in await _read(_COMPANY_SQL, key)] if key else []
    stored = await _read(_FLOAT_SQL, [key, *others]) if key else []  # all dates: the rule must not depend on the range
    if not any(r["ticker"] == key for r in stored):
        raise ValueError(f"{ticker!r} is not a ticker of reference.share_float")
    # A float that another ticker of the company has on any date is not a good one, also when the rule keeps it.
    shared = {r["float_shares"] for r in stored if r["ticker"] != key}
    good: list[dict] = []  # the rows so far with a good float
    rows: list[ShareFloat] = []
    older: dict[dt.date, list[str]] = {}  # the date of the good float: the days that get it
    empty: list[dt.date] = []
    for r in stored:
        if r["ticker"] != key or r["date"] > end:
            continue
        copy = _is_copy(r, stored)
        total = r["outstanding_shares"]
        last = next((g for g in reversed(good) if not _far_apart(total, g["outstanding_shares"])), None) if copy else None
        if total and r["float_shares"] and r["free_float_pct"] and r["float_shares"] not in shared:
            good.append(r)
        if r["date"] < start:
            continue
        if last:
            older.setdefault(last["date"], []).append(str(r["date"]))
        elif copy:
            empty.append(r["date"])
        floats: dict = {k: last and last[k] for k in ("free_float_pct", "float_shares")} if copy else {}
        rows.append(ShareFloat(**r | floats))
    if older:
        _warn(f"{key}: FMP gave the float of another ticker of the company. The last good float is used: "
              + "; ".join(f"the value of {day} for {', '.join(days)}" for day, days in older.items()), stacklevel=2)
    if empty:
        _warn(f"{key}: no float on {len(empty)} dates from {empty[0]} to {empty[-1]}: FMP gave the float of another "
              "ticker of the company", stacklevel=2)
    return rows
