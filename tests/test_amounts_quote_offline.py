"""The quote of key_metrics() and owner_earnings(): which fields it converts, the rate day, the rows with no rate and the
errors, with the database faked. The rows are made up."""
import asyncio
import warnings
from datetime import date
from decimal import Decimal

import pytest

from arora_data import _readers, forex, growth, ratios

# 1 EUR is 2 USD at the close of Friday 2024-12-27, thus the row of Tuesday 2024-12-31 carries it 4 days.
FRI, END = date(2024, 12, 27), date(2024, 12, 31)
MONEY = {"key_metrics": {"market_cap", "enterprise_value", "graham_number", "graham_net_net", "working_capital",
                         "invested_capital", "tangible_asset_value", "net_current_asset_value",
                         "free_cash_flow_to_equity", "free_cash_flow_to_firm"},
         "owner_earnings": {"owners_earnings", "owners_earnings_per_share", "growth_capex", "maintenance_capex"}}
CASES = [(ratios, ratios.key_metrics, ratios.KeyMetrics, "annual key metrics"),
         (growth, growth.owner_earnings, growth.OwnerEarnings, "owner earnings")]
IDS = [fn.__name__ for _, fn, *_ in CASES]
KEYS = {"ticker", "period", "fiscal_year", "fiscal_quarter", "date", "reported_currency", "quote", "quote_date"}


def stored_row(model, day, currency):
    """A stored row where each value field is 10."""
    row = {f: Decimal(10) for f in model.model_fields if f not in KEYS}
    return {**row, "ticker": "ZZ-B", "period": "annual", "fiscal_year": day.year, "date": day,
            "reported_currency": currency, **({"fiscal_quarter": 1} if "fiscal_quarter" in model.model_fields else {})}


@pytest.fixture
def db(monkeypatch):
    """The stored rows (change them in the test) and the reads of the table."""
    rows, reads = [], []

    async def read(sql, *args):
        reads.append(args)
        return [dict(r) for r in rows]

    async def pairs():
        return {"EURUSD"}

    async def prices(table, symbol, start, end):
        return [_readers.PriceBar(date=FRI, open=Decimal(9), high=Decimal(9), low=Decimal(2), close=Decimal(2), volume=None,
                                  vwap=None, currency=None)] if start <= FRI <= end else []

    monkeypatch.setattr(ratios, "_read", read)
    monkeypatch.setattr(growth, "_read", read)
    monkeypatch.setattr(forex, "_stored", pairs)
    monkeypatch.setattr(_readers, "_read_prices", prices)
    return rows, reads


@pytest.mark.parametrize(("module", "fn", "model", "kind"), CASES, ids=IDS)
def test_a_quote_converts_the_amounts_and_no_other_field(db, module, fn, model, kind):
    db[0].extend([stored_row(model, END, "EUR"), stored_row(model, date(2025, 12, 31), "USD")])
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        first, second = (r.model_dump() for r in asyncio.run(fn("zz.b", quote=" usd ")))
    values = set(model.model_fields) - KEYS
    assert {f for f in values if first[f] == Decimal(20)} == MONEY[fn.__name__]
    assert {first[f] for f in values - MONEY[fn.__name__]} == {Decimal(10)}
    assert (first["quote"], first["quote_date"], first["reported_currency"]) == ("USD", FRI, "EUR")
    assert {second[f] for f in values} == {Decimal(10)}  # already in quote
    assert (second["quote"], second["quote_date"]) == ("USD", None)


@pytest.mark.parametrize(("module", "fn", "model", "kind"), CASES, ids=IDS)
def test_a_row_with_no_rate_keeps_its_ratios_and_gives_one_warning(db, module, fn, model, kind):
    db[0].append(stored_row(model, date(2025, 1, 4), "EUR"))  # 8 days after the rate
    with pytest.warns(UserWarning) as caught:
        (got,) = asyncio.run(fn("ZZ-B", quote="USD"))
    assert [str(w.message) for w in caught] == [
        f"1 {kind} of ZZ-B have no USD rate in the 7 days up to their date: their amounts are None"]
    assert {f for f, v in got.model_dump().items() if v is None} == MONEY[fn.__name__] | {"quote_date"}


@pytest.mark.parametrize(("module", "fn", "model", "kind"), CASES, ids=IDS)
def test_no_quote_gives_the_stored_amounts_and_a_bad_quote_raises_before_the_read(db, module, fn, model, kind):
    db[0].append(stored_row(model, END, None))
    (got,) = asyncio.run(fn("ZZ-B"))
    assert got.model_dump() == {**db[0][0], "quote": None, "quote_date": None}
    with pytest.raises(ValueError, match=f"^1 {kind} of ZZ-B have no reported_currency: leave quote out$"):
        asyncio.run(fn("ZZ-B", quote="USD"))
    db[1].clear()
    with pytest.raises(ValueError, match="or None for the stored amounts$"):
        asyncio.run(fn("ZZ-B", quote="XXX"))
    assert db[1] == []
