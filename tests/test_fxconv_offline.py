"""The shared currency conversion (_fxconv), with no database. commodities(), crypto() and index() test it too."""
import asyncio
import warnings
from datetime import date, timedelta
from decimal import Decimal

import pytest

from arora_data import _fxconv, forex


def bar(day: date, open_: str | None, close: str) -> forex.FxBar:
    return forex.FxBar(pair="USDEUR", date=day, route="stored", open=None if open_ is None else Decimal(open_),
                       high=None, low=None, close=Decimal(close), volume=None, vwap=None)


FRI, MON = date(2026, 1, 2), date(2026, 1, 5)
FX = [bar(FRI, "0.90", "0.91"), bar(MON, "0.92", "0.93")]


def test_the_rate_of_a_day_and_the_carry_of_the_latest_earlier_close():
    rate = _fxconv.rates(FX)
    assert rate(date(2026, 1, 1)) is None  # before the first bar
    assert rate(FRI) == (Decimal("0.90"), Decimal("0.91"), FRI)
    assert rate(date(2026, 1, 3)) == (Decimal("0.91"), Decimal("0.91"), FRI)  # Saturday: Friday's close for both
    assert rate(MON) == (Decimal("0.92"), Decimal("0.93"), MON)
    assert rate(MON + timedelta(days=7)) == (Decimal("0.93"), Decimal("0.93"), MON)  # 7 days at most by default
    assert rate(MON + timedelta(days=8)) is None
    assert _fxconv.rates(FX, max_carry=None)(date(2026, 3, 1)) == (Decimal("0.93"), Decimal("0.93"), MON)
    assert _fxconv.rates([])(FRI) is None


def test_max_carry_limits_the_carry():
    rate = _fxconv.rates(FX, max_carry=timedelta(days=14))
    assert rate(MON + timedelta(days=14)) == (Decimal("0.93"), Decimal("0.93"), MON)
    assert rate(MON + timedelta(days=15)) is None
    assert _fxconv.rates(FX, max_carry=timedelta(0))(date(2026, 1, 3)) is None


def test_a_bar_of_the_day_with_no_open_gives_its_close_for_both():
    assert _fxconv.rates([bar(FRI, None, "0.91")])(FRI) == (Decimal("0.91"), Decimal("0.91"), FRI)


def test_times_keeps_the_digits_of_forex():
    assert _fxconv.times(Decimal("1.23456789012345"), Decimal("1")) == Decimal("1.23456789012")


def test_read_rates_reads_each_other_currency_once_from_the_lookback(monkeypatch):
    calls = []

    async def fake(base, quote, start, end):
        calls.append((base, quote, start, end))
        return [bar(start, None, "1")]

    monkeypatch.setattr(forex, "forex", fake)
    got = asyncio.run(_fxconv.read_rates(["JPY", "EUR", "JPY", "USD"], "EUR", FRI, MON))
    assert calls == [("JPY", "EUR", FRI - timedelta(days=14), MON), ("USD", "EUR", FRI - timedelta(days=14), MON)]
    assert list(got) == ["JPY", "USD"] and got["JPY"][0].date == FRI - timedelta(days=14)
    assert asyncio.run(_fxconv.read_rates(["EUR"], "EUR", FRI, MON)) == {}


def test_read_rates_raises_the_error_of_forex(monkeypatch):
    async def bad(base, quote, start, end):
        raise ValueError(f"{quote} is not a currency")

    monkeypatch.setattr(forex, "forex", bad)
    with pytest.raises(ValueError, match="XXX is not a currency"):
        asyncio.run(_fxconv.read_rates(["USD"], "XXX", FRI, MON))


def test_the_warnings_of_in_quote_point_at_the_caller_of_the_public_function(monkeypatch):
    async def no_rate(base, quote, start, end):
        return []

    async def public():  # in_quote() is 1 frame below the public function
        return await _fxconv.in_quote([{"date": FRI, "reported_currency": c, "x": Decimal(1)} for c in ("EUR", None)],
                                      "USD", _fxconv.Amounts(["x"], unknown="have no currency"), "rows")

    async def caller():
        return await public()

    async def public_usd():  # usd_in_quote() adds 1 frame
        return await _fxconv.usd_in_quote([{"date": FRI, "x": Decimal(1)}], "EUR", "x", "date", "rows")

    async def caller_usd():
        return await public_usd()

    monkeypatch.setattr(forex, "forex", no_rate)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        got = asyncio.run(caller())
    assert got == [{"date": FRI, "reported_currency": c, "x": None, "quote": "USD", "quote_date": None}
                   for c in ("EUR", None)]
    line = caller.__code__.co_firstlineno + 1
    assert [(str(w.message), w.filename, w.lineno) for w in caught] == [
        ("1 rows have no currency: their amounts are None", __file__, line),
        ("1 rows have no USD rate in the 7 days up to their date: their amounts are None", __file__, line)]
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert asyncio.run(caller_usd()) == [{"date": FRI, "x": None, "quote": "EUR", "quote_date": None}]
    assert [(w.filename, w.lineno) for w in caught] == [(__file__, caller_usd.__code__.co_firstlineno + 1)]
