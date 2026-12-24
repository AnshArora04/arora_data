"""The quote of usa_fund_holdings(), usa_etf_holdings() and usa_institutional_holdings(), with the database faked. The rows are made
up."""
import asyncio
import warnings
from datetime import date
from decimal import Decimal

import pytest

from arora_data import _readers, forex, holdings, ownership

# 1 EUR is 2 USD at the close of Friday 2026-02-27: a report of Saturday 2026-02-28 carries it 1 day.
FRI, REPORT, LATE = date(2026, 2, 27), date(2026, 2, 28), date(2026, 3, 31)
CASES = {
    "fund": (holdings.usa_fund_holdings, holdings, holdings.FundHolding, "report_date", "value_usd", "value_quote", "holdings of ZZF"),
    "etf": (holdings.usa_etf_holdings, holdings, holdings.EtfHolding, "as_of_date", "market_value", "market_value", "holdings of ZZF"),
    "13f": (ownership.usa_institutional_holdings, ownership, ownership.InstitutionalHolding, "date", "value", "value", "13F positions")}
KEYS = {"fund": "zzf", "etf": "zzf", "13f": "12"}
TEXT = {"symbol": "ZZF", "fund_symbol": "ZZF", "accession": "x", "form_type": "x", "cik": "x", "line_no": 1, "filed_date": REPORT}


@pytest.fixture(params=CASES)
def case(request, monkeypatch):
    """(call, day (change it in the test), reads, stored value field, served value field, words of the warning)"""
    fn, module, model, day_field, stored, served, what = CASES[request.param]
    day, reads = [REPORT], []

    async def read(sql, *args):
        reads.append(sql)
        if "AS found" in sql:
            return [{"found": True, "report_date": day[0]}]
        fields = [f for f in model.model_fields if f not in ("value_quote", "quote", "quote_date")]
        row = {**dict.fromkeys(fields), **{k: v for k, v in TEXT.items() if k in fields}, day_field: day[0]}
        return [{**row, stored: Decimal(10)}, {**row, stored: None}]

    async def pairs():
        return {"EURUSD"}

    async def prices(table, symbol, start, end):
        return [_readers.PriceBar(date=FRI, open=Decimal(9), high=Decimal(9), low=Decimal(2), close=Decimal(2), volume=None,
                                  vwap=None, currency=None)] if start <= FRI <= end else []

    monkeypatch.setattr(module, "_read", read)
    monkeypatch.setattr(forex, "_stored", pairs)
    monkeypatch.setattr(_readers, "_read_prices", prices)
    return lambda quote=None: asyncio.run(fn(KEYS[request.param], quote=quote)), day, reads, stored, served, what


def test_a_quote_gives_the_value_at_the_rate_of_the_report_date(case):
    call, _, _, stored, served, _ = case
    plain = call()
    assert [(getattr(r, stored), r.quote, r.quote_date) for r in plain] == [(10, None, None), (None, None, None)]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        eur, usd = call(" eur "), call("USD")
    assert [(getattr(r, served), r.quote, r.quote_date) for r in eur] == [(5, "EUR", FRI), (None, "EUR", FRI)]
    assert [(getattr(r, served), r.quote, r.quote_date) for r in usd] == [(10, "USD", None), (None, "USD", None)]
    changed = {served, "quote", "quote_date"}  # value_usd of a fund stays in US dollars
    assert [r.model_dump(exclude=changed) for r in eur] == [r.model_dump(exclude=changed) for r in plain]


def test_no_rate_gives_no_value_and_one_warning(case):
    call, day, _, _, served, what = case
    day[0] = LATE
    with pytest.warns(UserWarning) as caught:
        rows = call("EUR")
    assert len(caught) == 1 and str(caught[0].message).startswith(f"2 {what} have no EUR rate in the 7 days up to their ")
    assert [(getattr(r, served), r.quote, r.quote_date) for r in rows] == [(None, "EUR", None)] * 2


def test_a_bad_quote_raises_before_the_read(case):
    call, _, reads, *_ = case
    with pytest.raises(ValueError, match="or None for the stored values$"):
        call("XXX")
    assert reads == []
