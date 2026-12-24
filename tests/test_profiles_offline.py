"""company_profiles(): the ticker key, the unknown ticker, the row fields and the SQL that each
function sends, with the database faked. The rows are made up: FMP data is not published."""
import asyncio
import datetime as dt
import warnings
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, _readers, forex, usa_industry, profiles

ROW = {"ticker": "ZZTA", "company_name": "Made-Up Alpha Inc.", "sector": "Technology", "industry": "Software",
       "description": "A made-up company.", "website": "https://example.com", "full_time_employees": 120,
       "city": "Springfield", "state": "IL", "country": "US", "ceo": "A. Person", "beta": Decimal("1.1"),
       "market_cap": Decimal("1000000.00"), "price": Decimal("10.5"), "ipo_date": dt.date(2001, 2, 3),
       "exchange": "NASDAQ", "currency": "USD", "cik": "0000000001", "isin": "US0000000001", "cusip": "000000001",
       "image_url": None, "last_dividend": None, "volume": 1000, "average_volume": 900,
       "instrument_classification": "operating_company", "is_etf": False, "is_fund": False, "is_adr": False,
       "as_of": dt.date(2026, 12, 18)}
DOTTED = {**ROW, "ticker": "ZZ-B", "cik": None, "as_of": dt.date(2026, 5, 31)}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if sql == profiles._PROFILE_SQL:
            return [dict(r) for r in (ROW, DOTTED) if r["ticker"] == args[0]]
        assert sql == profiles._PROFILES_SQL
        return [dict(ROW), dict(DOTTED)]

    monkeypatch.setattr(profiles, "_read", read)
    return reads


def test_one_ticker(db):
    got = asyncio.run(profiles.company_profiles("ZZTA"))
    assert [p.model_dump() for p in got] == [{**ROW, "quote": None, "quote_date": None}]
    assert db == [(profiles._PROFILE_SQL, "ZZTA")]


def test_ticker_key(db):
    assert [p.ticker for p in asyncio.run(profiles.company_profiles(" zz.b "))] == ["ZZ-B"]
    assert db == [(profiles._PROFILE_SQL, "ZZ-B")]


def test_unknown_ticker_raises(db):
    with pytest.raises(ValueError, match=r"^'nope' is not a ticker of reference.company_profiles$"):
        asyncio.run(profiles.company_profiles("nope"))
    assert db == [(profiles._PROFILE_SQL, "NOPE")]


@pytest.mark.parametrize("ticker", ["", "  ", 5])
def test_blank_ticker_raises_with_no_read(db, ticker):
    with pytest.raises(ValueError, match=r"is not a ticker of reference.company_profiles$"):
        asyncio.run(profiles.company_profiles(ticker))
    assert db == []


def test_all_tickers(db):
    got = asyncio.run(profiles.company_profiles())
    assert [(p.ticker, p.cik, p.as_of) for p in got] == [("ZZTA", "0000000001", dt.date(2026, 12, 18)),
                                                         ("ZZ-B", None, dt.date(2026, 5, 31))]
    assert db == [(profiles._PROFILES_SQL,)]


@pytest.mark.parametrize(("sql", "end"), [(profiles._PROFILE_SQL, " WHERE ticker = $1\n"),
                                           (profiles._PROFILES_SQL, " ORDER BY ticker\n")])
def test_sql_selects_each_field_of_the_row_and_the_eastern_date(sql, end):
    select, rest = sql.split("  FROM ")
    assert rest == f"reference.company_profiles\n{end}"
    assert select.rstrip().endswith("ingested_at::date AS as_of")
    assert [c.split()[-1] for c in select.removeprefix("\nSELECT ").split(",")] == [
        f for f in profiles.CompanyProfile.model_fields if f not in ("quote", "quote_date")]


def test_synthetic_mode_serves_made_up_profiles_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(profiles, "_read", profiles._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "reference"))
    import _synthetic_profiles  # pyright: ignore[reportMissingImports] - on sys.path only at run time

    _synthetic_profiles.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(profiles.company_profiles())
    assert [p.ticker for p in got] == sorted(p.ticker for p in got) and len(got) == 10
    assert asyncio.run(profiles.company_profiles("brk.b"))[0].company_name == "Synthetic BRK-B Inc."
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod


# Made-up EURUSD bars (date, open, close). USD to EUR is 1 / EURUSD: 0.5 on 2026-05-29, 0.8 on 2026-09-01 and on
# 2026-12-18 (the open of 2026-12-18 is 9, thus a swap of open and close shows).
FX_BARS = [(dt.date(2026, 5, 29), "2", "2"), (dt.date(2026, 9, 1), "1.25", "1.25"), (dt.date(2026, 12, 18), "9", "1.25")]


@pytest.fixture
def fx(monkeypatch):
    """forex() faked with FX_BARS."""
    bars = list(FX_BARS)

    async def stored():
        return {"EURUSD"}

    async def read_prices(table, symbol, start, end):
        return [_readers.PriceBar(date=d, open=Decimal(o), high=Decimal(o), low=Decimal(c), close=Decimal(c), volume=None,
                                  vwap=None, currency=None) for d, o, c in bars if symbol == "EURUSD" and start <= d <= end]

    monkeypatch.setattr(forex, "_stored", stored)
    monkeypatch.setattr(_readers, "_read_prices", read_prices)
    return bars


def test_a_quote_converts_price_market_cap_and_last_dividend_at_the_as_of_rate(db, fx, monkeypatch):
    monkeypatch.setitem(ROW, "last_dividend", Decimal("0.25"))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        rows = asyncio.run(profiles.company_profiles(quote=" eur "))
    # ZZTA (as_of 2026-12-18) gets the close of its day; ZZ-B (as_of 2026-05-31) carries the close of 2026-05-29.
    assert [(r.ticker, r.price, r.market_cap, r.last_dividend, r.beta, r.volume, r.quote, r.quote_date) for r in rows] == [
        ("ZZTA", Decimal("8.40"), Decimal("800000.0000"), Decimal("0.200"), Decimal("1.1"), 1000, "EUR",
         dt.date(2026, 12, 18)),
        ("ZZ-B", Decimal("5.25"), Decimal("500000.000"), None, Decimal("1.1"), 1000, "EUR", dt.date(2026, 5, 29))]


def test_a_row_with_no_rate_in_7_days_keeps_its_row_with_no_amounts_and_1_warning(db, fx):
    fx[:] = [FX_BARS[2]]
    with pytest.warns(UserWarning) as got:
        rows = asyncio.run(profiles.company_profiles(quote="EUR"))
    assert [str(w.message) for w in got] == [
        "1 profiles have no EUR rate in the 7 days up to their as_of: their price, market_cap and last_dividend are None"]
    assert [(r.ticker, r.price, r.market_cap, r.quote, r.quote_date) for r in rows] == [
        ("ZZTA", Decimal("8.40"), Decimal("800000.0000"), "EUR", dt.date(2026, 12, 18)), ("ZZ-B", None, None, "EUR", None)]


def test_a_quote_of_the_stored_currency_keeps_the_values(db, fx):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        (row,) = asyncio.run(profiles.company_profiles("ZZTA", quote="usd"))
    assert (row.price, row.market_cap, row.quote, row.quote_date) == (Decimal("10.5"), Decimal("1000000.00"), "USD", None)


def test_an_empty_table_with_a_quote_gives_an_empty_list(db, fx, monkeypatch):
    async def empty(sql):
        return []

    monkeypatch.setattr(profiles, "_read", empty)
    assert asyncio.run(profiles.company_profiles(quote="EUR")) == []


def test_a_profile_with_no_currency_and_a_quote_raises(db, fx, monkeypatch):
    monkeypatch.setitem(ROW, "currency", None)
    with pytest.raises(ValueError, match="^1 profiles have no currency: leave quote out$"):
        asyncio.run(profiles.company_profiles("ZZTA", quote="EUR"))


@pytest.mark.parametrize("quote", ["XAU", "", 5])
def test_a_bad_quote_raises_before_the_read(db, fx, quote):
    with pytest.raises(ValueError, match="use a currency that forex\\(\\) can price"):
        asyncio.run(profiles.company_profiles("ZZTA", quote=quote))
    assert db == []
