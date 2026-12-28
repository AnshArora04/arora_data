"""One made-up forex pair for the quote of the fundamentals functions: 1 EUR is 1.25 USD on each weekday from
2018-01-01.

_synthetic_ratios.py, _synthetic_growth.py and _synthetic_statements.py call use(). A row before 2018 has no rate (no
amounts and a warning).
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data import _readers, forex

FIRST, RATE, SATURDAY = dt.date(2018, 1, 1), Decimal("1.25"), 5


async def _stored() -> set[str]:
    return {"EURUSD"}


async def _read_prices(table: str, symbol: str, start: dt.date, end: dt.date) -> list[_readers.PriceBar]:
    if (table, symbol) != ("forex.prices", "EURUSD"):
        raise RuntimeError("synthetic data has no other price read")
    first = max(start, FIRST)
    days = [first + dt.timedelta(i) for i in range((end - first).days + 1)]
    return [_readers.PriceBar(date=d, open=RATE, high=RATE, low=RATE, close=RATE, volume=None, vwap=None, currency=None)
            for d in days if d.weekday() < SATURDAY]


def use() -> None:
    forex._stored = _stored
    _readers._read_prices = _read_prices
