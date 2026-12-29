"""stock(): the SQL and its arguments, the ticker key, the default end, the row mapping, the unknown ticker and the
empty range, with the database faked."""
import asyncio
import warnings
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import polars as pl
import pytest

from arora_data import forex, stock

# Made-up bars in the shape of the table: the day before and the day of a 4:1 split.
BARS = [
    {"date": date(2020, 6, 12), "open": Decimal("400.10"), "high": Decimal("404.00"), "low": Decimal("398.00"),
     "close": Decimal("402.00"), "volume": 1000000, "split_factor": Decimal("0.25"),
     "total_return_factor": Decimal("0.95"), "currency": "USD", "exchange": None},
    {"date": date(2020, 6, 15), "open": Decimal("100.50"), "high": Decimal("102"), "low": Decimal("99"),
     "close": Decimal("101.00"), "volume": None, "split_factor": Decimal("1"),
     "total_return_factor": Decimal("0.95"), "currency": "USD", "exchange": None},
]
START, END = date(2020, 6, 1), date(2020, 7, 31)


@pytest.fixture
def bad():
    """The held days of the database, (ticker, date) -> "all" or "return": a test adds its own."""
    return {}


@pytest.fixture
def db(monkeypatch, bad):
    reads = []
    stored = {"AAPL": BARS, "BRK-B": [], "MSFT": BARS[1:], "ZZA": BARS, "ZZB": BARS}  # BRK-B is stored, with no bar in the range

    async def read(sql, *args):
        reads.append((sql, *args))
        tickers = [t for t in stored if t in args[0]]
        if sql == stock._KNOWN_SQL:
            return [{"ticker": t} for t in tickers]
        assert sql == stock._STOCK_SQL
        return [{"ticker": t, **b, "held": bad.get((t, b["date"]))} for t in tickers for b in stored[t]]

    monkeypatch.setattr(stock, "_read", read)
    return reads


def test_stock_gives_the_stored_bars_with_the_ticker(db):
    got = asyncio.run(stock.stock("AAPL", START, END))
    assert [b.model_dump() for b in got] == [{"ticker": "AAPL", **b, "quote": None, "quote_date": None} for b in BARS]
    assert db == [(stock._STOCK_SQL, ["AAPL"], START, END)]


def test_stock_sql_reads_the_tickers_in_the_us_region_in_the_range_oldest_first():
    assert "WHERE ticker = ANY($1) AND region = 'us' AND date >= $2 AND date <= $3" in stock._STOCK_SQL
    assert stock._STOCK_SQL.rstrip().endswith("ORDER BY ticker, date")
    assert "WHERE ticker = k.ticker AND region = 'us' LIMIT 1" in stock._KNOWN_SQL


def test_stock_ticker_key(db):
    assert asyncio.run(stock.stock(" brk.b ", START, END)) == []
    assert db[0] == (stock._STOCK_SQL, ["BRK-B"], START, END)
    assert {b.ticker for b in asyncio.run(stock.stock(" aapl ", START, END))} == {"AAPL"}


def test_stock_default_end_is_today_in_eastern_time(db, monkeypatch):
    monkeypatch.setattr(stock, "today_et", lambda: date(2020, 9, 1))
    asyncio.run(stock.stock("AAPL", START))
    assert db[0] == (stock._STOCK_SQL, ["AAPL"], START, date(2020, 9, 1))


def test_stored_ticker_with_no_bar_in_the_range_gives_an_empty_list(db):
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # a stored ticker is not an unknown one
        assert asyncio.run(stock.stock("BRK-B", START, END)) == []
    assert db == [(stock._STOCK_SQL, ["BRK-B"], START, END), (stock._KNOWN_SQL, ["BRK-B"])]


@pytest.mark.parametrize("ticker", ["ZZZZ", "", None, 5])
def test_unknown_ticker_raises(db, ticker):
    with pytest.raises(ValueError, match=r"^market.daily_prices has no ticker "):
        asyncio.run(stock.stock(ticker, START, END))
    assert [sql for sql, *_ in db] == [stock._STOCK_SQL, stock._KNOWN_SQL]


def test_a_list_gives_one_flat_list_with_one_read(db):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        got = asyncio.run(stock.stock(["msft", " aapl "], START, END))
    assert [(b.ticker, b.date) for b in got] == [("AAPL", BARS[0]["date"]), ("AAPL", BARS[1]["date"]),
                                                 ("MSFT", BARS[1]["date"])]
    assert db == [(stock._STOCK_SQL, ["MSFT", "AAPL"], START, END)]


def test_a_list_names_each_unknown_ticker_in_one_warning_and_gives_the_other_bars(db):
    with pytest.warns(UserWarning) as caught:
        got = asyncio.run(stock.stock(["zzzz", "AAPL", "", "BRK.B"], START, END))
    assert [str(w.message) for w in caught] == [
        "market.daily_prices has no ticker 'zzzz', '': no bars for them"]  # not BRK-B: it is stored
    assert [b.ticker for b in got] == ["AAPL", "AAPL"]
    assert db[1:] == [(stock._KNOWN_SQL, ["", "BRK-B", "ZZZZ"])]
    with pytest.warns(UserWarning, match="^market.daily_prices has no ticker 'ZZZZ': no bars for it$"):
        assert asyncio.run(stock.stock(["ZZZZ", "BRK-B"], START, END)) == []


def test_a_double_ticker_gives_its_bars_one_time_and_its_name_one_time(db):
    with pytest.warns(UserWarning, match="^market.daily_prices has no ticker 'ZZZZ': no bars for it$"):
        got = asyncio.run(stock.stock(["AAPL", "ZZZZ", "aapl", "ZZZZ"], START, END))
    assert [(b.ticker, b.date) for b in got] == [("AAPL", b["date"]) for b in BARS]


def test_a_list_with_only_unknown_tickers_raises_and_names_them_all(db):
    with pytest.raises(ValueError, match="^market.daily_prices has no ticker 'ZZZZ', 'YYYY'$"):
        asyncio.run(stock.stock(["ZZZZ", "YYYY"], START, END))


def test_an_empty_list_gives_an_empty_list(db):
    assert asyncio.run(stock.stock([], START, END)) == []


@pytest.mark.parametrize("ticker", [("AAPL",), {"AAPL"}, pl.Series(["AAPL"])], ids=["tuple", "set", "column"])
def test_another_collection_than_a_list_raises_before_any_read(db, ticker):
    with pytest.raises(TypeError, match=f"^ticker must be a str or a list, not {type(ticker).__name__}$"):
        asyncio.run(stock.stock(ticker, START, END))
    assert db == []


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        asyncio.run(stock.stock("AAPL", END, START))
    assert db == []


def test_synthetic_stock_replaces_the_stock_read_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    from arora_data import _db, _readers, fred
    for obj, attr in [(_db, "_pool"), (stock, "_read"), (forex, "_stored"), (_readers, "_read_prices"),
                      (warnings, "formatwarning")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks"))
    import _synthetic_stock  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    _synthetic_stock.use()
    bars = asyncio.run(stock.stock("aapl", date(2020, 6, 11), date(2020, 6, 16)))
    assert [b.date for b in bars] == [date(2020, 6, 11), date(2020, 6, 12), date(2020, 6, 15), date(2020, 6, 16)]
    assert not [b for b in asyncio.run(stock.stock("AAPL", date(2019, 12, 25), date(2020, 1, 1)))
                if (b.date.month, b.date.day) in {(12, 25), (1, 1)}]  # the market is closed
    before, after = bars[1], bars[2]
    assert (before.split_factor, after.split_factor) == (Decimal("0.25"), 1)
    assert before.close is not None and after.close is not None  # no quote: the stored prices
    assert Decimal("0.8") < after.close / (before.close * before.split_factor) < Decimal("1.2")  # the split, not a crash
    assert before.total_return_factor is not None and after.total_return_factor is not None
    assert before.total_return_factor == after.total_return_factor < 1  # no quarter end between them, many after
    both = asyncio.run(stock.stock(["MSFT", "AAPL"], date(2020, 6, 11), date(2020, 6, 16)))
    assert both == bars + asyncio.run(stock.stock("MSFT", date(2020, 6, 11), date(2020, 6, 16)))
    with pytest.warns(UserWarning, match=r"^stock\(\) leaves out days .*: ZZHOLD 2024-06-27 to 2024-06-28 \(2 days\)$"):
        held = asyncio.run(stock.stock("ZZHOLD", date(2024, 6, 27), date(2024, 7, 2)))
    assert [b.date for b in held] == [date(2024, 7, 1), date(2024, 7, 2)]
    with pytest.warns(UserWarning, match=r"^stock\(\) gives no total_return_factor .*: ZZRETURN 2024-06-28 to 2024-06-28 "):
        held = asyncio.run(stock.stock("ZZRETURN", date(2024, 6, 28), date(2024, 7, 1)))
    assert [(b.date, b.total_return_factor is None) for b in held] == [(date(2024, 6, 28), True), (date(2024, 7, 1), False)]
    newest = asyncio.run(stock.stock("MSFT", date(2026, 1, 1)))[-1]
    assert (newest.split_factor, newest.total_return_factor) == (1, 1)
    with pytest.raises(ValueError, match="market.daily_prices has no ticker"):
        asyncio.run(stock.stock("ZZZZ", date(2026, 1, 1)))
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(fred.fred("DFF", date(2026, 1, 1)))  # a read it does not replace must not reach prod


def _left(got):
    return [(b.ticker, b.date) for b in got]


FRIDAY, MONDAY = BARS[0]["date"], BARS[1]["date"]
LEFT_OUT = "stock() leaves out days with a price or a split_factor that is proved wrong: "
NO_RETURN = "gives no total_return_factor on days where it is proved wrong: "


def test_the_days_that_are_left_out_give_one_warning_that_names_them(db, bad):
    bad["ZZA", FRIDAY] = "all"
    with pytest.warns(UserWarning) as caught:
        got = asyncio.run(stock.stock(["MSFT", "ZZA", "ZZB"], START, END))
    assert _left(got) == [("MSFT", MONDAY), ("ZZA", MONDAY), ("ZZB", FRIDAY), ("ZZB", MONDAY)]
    assert [str(w.message) for w in caught] == [LEFT_OUT + "ZZA 2020-06-12 to 2020-06-12 (1 day)"]


def test_each_ticker_with_days_that_are_left_out_is_in_the_one_warning(db, bad):
    bad |= {("ZZA", FRIDAY): "all", ("ZZA", MONDAY): "all", ("ZZB", MONDAY): "all"}
    with pytest.warns(UserWarning) as caught:
        assert _left(asyncio.run(stock.stock(["ZZA", "ZZB"], START, END))) == [("ZZB", FRIDAY)]
    assert [str(w.message) for w in caught] == [
        LEFT_OUT + "ZZA 2020-06-12 to 2020-06-15 (2 days), ZZB 2020-06-15 to 2020-06-15 (1 day)"]


def test_two_tickers_next_to_each_other_with_the_same_kind_are_named_apart(db, bad):
    bad |= {(t, d): "all" for t in ("ZZA", "ZZB") for d in (FRIDAY, MONDAY)}
    with pytest.warns(UserWarning) as caught:
        assert asyncio.run(stock.stock(["ZZA", "ZZB"], START, END)) == []
    assert [str(w.message) for w in caught] == [
        LEFT_OUT + "ZZA 2020-06-12 to 2020-06-15 (2 days), ZZB 2020-06-12 to 2020-06-15 (2 days)"]


def test_the_warning_names_the_line_of_the_caller(db, bad):
    bad["ZZA", FRIDAY] = "all"

    async def caller():
        return await stock.stock("ZZA", START, END)

    with pytest.warns(UserWarning) as caught:
        asyncio.run(caller())
    assert caught[0].filename == __file__


def test_a_ticker_with_no_day_left_gives_an_empty_list_and_is_not_unknown(db, bad):
    bad |= {("ZZA", FRIDAY): "all", ("ZZA", MONDAY): "all"}
    with pytest.warns(UserWarning) as caught:
        assert asyncio.run(stock.stock("ZZA", START, END)) == []
    assert [str(w.message) for w in caught] == [LEFT_OUT + "ZZA 2020-06-12 to 2020-06-15 (2 days)"]
    assert db == [(stock._STOCK_SQL, ["ZZA"], START, END)]  # its bars are stored: no second question


def test_a_day_with_only_a_wrong_return_keeps_its_bar_with_no_total_return_factor(db, bad):
    bad["ZZA", FRIDAY] = "return"
    with pytest.warns(UserWarning) as caught:
        got = asyncio.run(stock.stock("ZZA", START, END))
    assert [b.model_dump(exclude={"ticker", "quote", "quote_date"}) for b in got] == [
        {**BARS[0], "total_return_factor": None}, BARS[1]]
    assert [str(w.message) for w in caught] == ["stock() " + NO_RETURN + "ZZA 2020-06-12 to 2020-06-12 (1 day)"]


def test_the_one_warning_names_the_two_kinds_apart(db, bad):
    bad |= {("ZZA", FRIDAY): "all", ("ZZA", MONDAY): "return", ("ZZB", MONDAY): "return"}
    with pytest.warns(UserWarning) as caught:
        got = asyncio.run(stock.stock(["ZZA", "ZZB"], START, END))
    assert [(b.ticker, b.date, b.total_return_factor) for b in got] == [
        ("ZZA", MONDAY, None), ("ZZB", FRIDAY, Decimal("0.95")), ("ZZB", MONDAY, None)]
    assert [str(w.message) for w in caught] == [
        LEFT_OUT + "ZZA 2020-06-12 to 2020-06-12 (1 day); it " + NO_RETURN
        + "ZZA 2020-06-15 to 2020-06-15 (1 day), ZZB 2020-06-15 to 2020-06-15 (1 day)"]


def test_a_run_from_no_return_to_left_out_splits_on_the_day(db, bad):
    bad |= {("ZZA", FRIDAY): "return", ("ZZA", MONDAY): "all"}
    with pytest.warns(UserWarning) as caught:
        got = asyncio.run(stock.stock("ZZA", START, END))
    assert [(b.date, b.close, b.total_return_factor) for b in got] == [(FRIDAY, BARS[0]["close"], None)]
    assert [str(w.message) for w in caught] == [
        LEFT_OUT + "ZZA 2020-06-15 to 2020-06-15 (1 day); it " + NO_RETURN + "ZZA 2020-06-12 to 2020-06-12 (1 day)"]


def test_the_sql_marks_the_days_of_the_active_holds():
    # test_prod.py runs this SQL on made-up rows: the limits of a range, an overlap, a lifted row and the two parts.
    sql = " ".join(stock._STOCK_SQL.split())
    assert "CASE WHEN date <@ all_days THEN 'all' WHEN date <@ return_days THEN 'return' END AS held" in sql
    days = "range_agg(daterange(bad_from, first_good_day)) FILTER (WHERE part"
    assert f"{days} <> 'return') AS all_days, {days} = 'return') AS return_days" in sql
    assert "FROM market.price_holds WHERE lifted_on IS NULL GROUP BY ticker" in sql
    assert "reason" not in sql  # the proof is internal


def _rate(day, open_, close):
    return forex.FxBar(pair="USDEUR", date=day, route="inverted", open=None if open_ is None else Decimal(open_),
                       high=None, low=None, close=Decimal(close), volume=None)


@pytest.fixture
def fx(db, monkeypatch):
    """forex() with USD/EUR from 2020-06-12 (a Friday): no rate on Monday 2020-06-15."""
    calls = []
    rates = [_rate(date(2020, 6, 12), "0.84", "0.85")]

    async def stored():
        calls.append("stored")
        return {"EURUSD", "USDJPY"}

    async def fake(base, quote, start, end):
        calls.append((base, quote, start, end))
        return [r for r in rates if start <= r.date <= end]

    monkeypatch.setattr(forex, "_stored", stored)
    monkeypatch.setattr(forex, "forex", fake)
    return calls, rates


def test_a_quote_converts_open_and_close_with_the_carry_and_drops_high_and_low(db, fx):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        got = asyncio.run(stock.stock("AAPL", START, END, quote=" eur "))
    assert [(b.date, b.open, b.high, b.low, b.close, b.quote, b.quote_date) for b in got] == [
        (date(2020, 6, 12), Decimal("336.084"), None, None, Decimal("341.7"), "EUR", date(2020, 6, 12)),
        (date(2020, 6, 15), Decimal("85.425"), None, None, Decimal("85.85"), "EUR", date(2020, 6, 12))]  # the carry
    assert [(b.volume, b.split_factor, b.total_return_factor, b.currency) for b in got] == [
        (r["volume"], r["split_factor"], r["total_return_factor"], "USD") for r in BARS]
    assert fx[0] == ["stored", ("USD", "EUR", START - timedelta(days=14), END),
                     ("USD", "EUR", date(1900, 1, 1), START - timedelta(days=15))]  # the window starts after START
    assert db == [(stock._STOCK_SQL, ["AAPL"], START, END)]


def test_a_quote_leaves_out_the_same_days(db, bad, fx):
    bad["ZZA", FRIDAY] = "all"
    with pytest.warns(UserWarning, match="^" + LEFT_OUT.replace("(", r"\(").replace(")", r"\)")):
        got = asyncio.run(stock.stock("ZZA", START, END, quote="EUR"))
    assert [(b.date, b.quote) for b in got] == [(MONDAY, "EUR")]
    bad["ZZA", FRIDAY] = "return"
    with pytest.warns(UserWarning, match=NO_RETURN):
        got = asyncio.run(stock.stock("ZZA", START, END, quote="EUR"))
    assert [(b.date, b.close is None, b.total_return_factor) for b in got] == [
        (FRIDAY, False, None), (MONDAY, False, Decimal("0.95"))]


def test_a_bar_before_the_first_rate_stays_with_no_prices_and_a_warning(db, fx):
    fx[1][:] = [_rate(date(2020, 6, 15), "0.86", "0.87")]
    with pytest.warns(UserWarning, match="^1 bars of AAPL have no EUR rate in the 7 days up to their date"):
        got = asyncio.run(stock.stock("AAPL", START, END, quote="EUR"))
    assert [(b.date, b.open, b.close, b.quote_date, b.volume) for b in got] == [
        (date(2020, 6, 12), None, None, None, 1000000),
        (date(2020, 6, 15), Decimal("86.43"), Decimal("87.87"), date(2020, 6, 15), None)]


def test_the_warning_of_a_list_names_each_ticker_with_no_rate_one_time(db, fx):
    fx[1][:] = []
    with pytest.warns(UserWarning, match="^3 bars of AAPL, MSFT have no EUR rate in the 7 days up to their date"):
        got = asyncio.run(stock.stock(["AAPL", "MSFT"], START, END, quote="EUR"))
    assert [(b.ticker, b.close) for b in got] == [("AAPL", None), ("AAPL", None), ("MSFT", None)]


def test_a_bar_already_in_the_quote_stays_as_stored(db, fx):
    got = asyncio.run(stock.stock("AAPL", START, END, quote="usd"))
    stored = [{"ticker": "AAPL", **b, "quote": "USD", "quote_date": None} for b in BARS]
    assert [b.model_dump() for b in got] == stored
    assert fx[0] == ["stored"]  # no forex read


@pytest.mark.parametrize("quote", ["XXX", "ALL", "", 5])
def test_a_quote_that_forex_cannot_price_raises_before_the_stock_read(db, fx, quote):
    with pytest.raises(ValueError, match="use a currency that forex\\(\\) can price, or None for the stored prices"):
        asyncio.run(stock.stock("AAPL", START, END, quote=quote))
    assert db == []


def test_synthetic_stock_has_a_eur_quote_from_2000(monkeypatch):
    from arora_data import _db, _readers
    for obj, attr in [(_db, "_pool"), (stock, "_read"), (forex, "_stored"), (_readers, "_read_prices"),
                      (warnings, "formatwarning")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks"))
    import _synthetic_stock  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    _synthetic_stock.use()
    with pytest.warns(UserWarning, match="^2 bars of AAPL have no EUR rate in the 7 days up to their date"):
        bars = asyncio.run(stock.stock("AAPL", date(1999, 12, 30), date(2000, 1, 4), quote="EUR"))
    assert [(b.date, b.close is None, b.quote_date) for b in bars] == [
        (date(1999, 12, 30), True, None), (date(1999, 12, 31), True, None), (date(2000, 1, 3), False, date(2000, 1, 3)),
        (date(2000, 1, 4), False, date(2000, 1, 4))]
    with pytest.raises(ValueError, match="'JPY': use a currency that forex"):
        asyncio.run(stock.stock("AAPL", date(2000, 1, 3), quote="JPY"))
    with pytest.raises(RuntimeError, match="synthetic data has no other price read"):
        asyncio.run(_readers._read_prices("forex.prices", "USDJPY", date(2000, 1, 3), date(2000, 1, 4)))


def test_a_rate_carries_7_days_and_a_longer_gap_gives_no_prices(db, fx):
    fx[1][:] = [_rate(date(2020, 6, 5), "0.84", "0.85")]  # 7 days before 2020-06-12, 10 days before 2020-06-15
    with pytest.warns(UserWarning, match="^1 bars of AAPL have no EUR rate in the 7 days up to their date"):
        got = asyncio.run(stock.stock("AAPL", START, END, quote="EUR"))
    assert [(b.date, b.close, b.quote_date, b.volume) for b in got] == [
        (date(2020, 6, 12), Decimal("341.7"), date(2020, 6, 5), 1000000), (date(2020, 6, 15), None, None, None)]
