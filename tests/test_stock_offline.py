"""stock(): the SQL and its arguments, the ticker key, the default end, the row mapping, the unknown ticker and the
empty range, with the database faked."""
import asyncio
import re
import warnings
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import polars as pl
import pytest

from arora_data import forex, stock, sync
from arora_data.frames import to_df

# Made-up bars in the shape of the table: the day before and the day of a 4:1 split.
BARS = [
    {"date": date(2020, 6, 12), "open": Decimal("400.10"), "high": Decimal("404.00"), "low": Decimal("398.00"),
     "close": Decimal("402.00"), "volume": 1000000, "split_factor": Decimal("0.25"),
     "total_return_factor": Decimal("0.95"), "currency": "USD"},
    {"date": date(2020, 6, 15), "open": Decimal("100.50"), "high": Decimal("102"), "low": Decimal("99"),
     "close": Decimal("101.00"), "volume": None, "split_factor": Decimal("1"),
     "total_return_factor": Decimal("0.95"), "currency": "USD"},
]
# The same bars from stock(), by hand: the prices x 0.25 and the volume x 4 before the split, no change after it. The return
# of the second day is 101 / 100.5 - 1. The first one is the first stored bar.
RETURNS = ("price_return", "dividend_return", "total_return")
ADJUSTED = [
    {**BARS[0], "open": Decimal("100.025"), "high": Decimal(101), "low": Decimal("99.5"), "close": Decimal("100.5"),
     "volume": Decimal(4000000), "adjusted_close": Decimal("95.475"), **dict.fromkeys(RETURNS)},
    {**BARS[1], "adjusted_close": Decimal("95.95"), "price_return": Decimal("0.0049751244"), "dividend_return": Decimal(0), "total_return": Decimal("0.0049751244")}]
for _bar in ADJUSTED:
    del _bar["total_return_factor"]
START, END = date(2020, 6, 1), date(2020, 7, 31)
NO_BAR = {**dict.fromkeys(("open", "high", "low", "close", "adjusted_close", "volume", "split_factor", "quote_date", *RETURNS)),
          "filled": False}  # an open day with no good price
MARKS = {"held": None, "before_step": False, "listed": None, "adj_listed": None}  # no hold and no listed dividend


@pytest.fixture
def bad():
    """The held days of the database, (ticker, date) -> "all" or "return": a test adds its own."""
    return {}


@pytest.fixture
def closed():
    """The closed weekdays of the made-up calendar: a test adds its own."""
    return []


@pytest.fixture
def db(monkeypatch, bad, closed):
    reads = []
    stored = {"AAPL": BARS, "BRK-B": [{**BARS[0], "date": date(2020, 5, 1)}], "MSFT": BARS[1:], "ZZA": BARS, "ZZB": BARS,  # BRK-B has a bar before START
              "ZZC": [*BARS, {**BARS[1], "date": date(2020, 6, 16)}]}

    async def read(sql, *args):
        if sql == stock._CLOSED_SQL:
            return [{"date": d} for d in closed]
        reads.append((sql, *args))
        assert sql == stock._STOCK_SQL
        tickers = [t for t in stored if t in args[0]]
        return [{"ticker": t, **b, **MARKS, "held": bad.get((t, b["date"]))} for t in tickers for b in stored[t]]

    monkeypatch.setattr(stock, "_read", read)
    return reads


def test_stock_gives_the_split_adjusted_bars_with_the_ticker(db):
    got = asyncio.run(stock.stock("AAPL", START, END))
    assert [b.model_dump() for b in got] == [
        {"ticker": "AAPL", **b, "quote": None, "quote_date": None, "filled": False} for b in ADJUSTED]
    assert db == [(stock._STOCK_SQL, ["AAPL"], START, END, stock._CHECKED_TO)]


def bars_of(monkeypatch, *bars):
    """stock("ZZA") on these stored bars: (close, volume, split_factor), all other prices as the close."""
    async def read(sql, *_):
        if sql == stock._CLOSED_SQL:
            return []
        assert sql == stock._STOCK_SQL
        return [{**BARS[0], **MARKS, "ticker": "ZZA", "date": date(2020, 6, 1) + timedelta(i), "volume": volume,
                 "split_factor": Decimal(factor), **dict.fromkeys(("open", "high", "low", "close"), Decimal(close))}
                for i, (close, volume, factor) in enumerate(bars)]

    monkeypatch.setattr(stock, "_read", read)
    return asyncio.run(stock.stock("ZZA", START, END))


# FMP's factor has 16 decimals: 1/3 and 1/60 are not exact. The last one is many reverse splits, one after the other.
@pytest.mark.parametrize("bar", [("402.10", 1000001, "0.25"), ("12.345678", 98765432101, "0.3333333333333333"),
                                 ("812.340000", 3141593, "0.0166666666666667"),
                                 ("2.71", 1500000, "1234567.8901234567890123"),
                                 ("0.000200", 7, "900000000000"), ("5", None, "4")])
def test_the_split_factor_gives_the_original_price_and_volume_back(monkeypatch, bar):
    (got,) = bars_of(monkeypatch, bar)
    close, volume, factor = bar
    assert got.split_factor == Decimal(factor)
    for price in (got.open, got.high, got.low, got.close):
        assert price is not None and round(price / got.split_factor, 12) == Decimal(close)
    assert (got.volume is None) if volume is None else round((got.volume or 0) * got.split_factor) == volume


def test_a_serial_reverse_splitter_keeps_a_part_of_a_share_and_fits_in_a_table(monkeypatch):
    bars = bars_of(monkeypatch, ("0.0002", 1, "900000000000"), ("0.5", 3000000000, "0.0123456789012345"), ("7", 0, "1"))
    assert (bars[0].close, bars[2].volume) == (Decimal(180000000), 0)
    assert bars[0].volume and abs(bars[0].volume * 900000000000 - 1) < Decimal("1e-10")
    df = to_df(bars, stock.StockBar)  # it raises when a value does not fit
    assert df["volume"].to_list() == [b.volume for b in bars] and df["close"].to_list() == [b.close for b in bars]
    assert str(bars_of(monkeypatch, ("7", 1000000, "1.0000000000000000"))[0].volume) == "1000000"  # not 1E+6


def test_stock_sql_reads_the_tickers_in_the_us_region_in_the_range_oldest_first():
    assert "WHERE ticker = ANY($1) AND region = 'us' AND date >= $2::date - 10 AND date <= $3::date + 10" in stock._STOCK_SQL
    assert stock._STOCK_SQL.rstrip().endswith("ORDER BY ticker, date")
    older = "WHERE p.ticker = k.ticker AND p.region = 'us' AND p.date < $2::date - 10 AND p.date NOT IN (SELECT date FROM closed) ORDER BY p.date DESC LIMIT 1"
    assert older in " ".join(stock._STOCK_SQL.split()) and "SELECT DISTINCT unnest($1::text[])" in stock._STOCK_SQL
    sql = " ".join(stock._STOCK_SQL.split())
    assert "AND n.date >= $2::date - 10 AND n.date < $2::date AND n.date NOT IN" in sql  # only when it is necessary
    later = "WHERE p.ticker = k.ticker AND p.region = 'us' AND p.date > $3::date + 10 AND p.date NOT IN (SELECT date FROM closed) ORDER BY p.date DESC LIMIT 1"
    assert later in sql and "AND n.date > $3::date AND n.date <= $3::date + 10 AND n.date NOT IN" in sql
    assert sql.count("NOT IN (SELECT date FROM closed)") == 5  # each read of the bars
    # These conditions change no row, only the time.
    assert sql.count("WHERE n.ticker = k.ticker AND n.ticker = ANY($1) AND") == 2
    assert "AND d.ex_date BETWEEN $2::date - 10 AND $3::date + 10" in sql
    assert "BETWEEN '1990-01-01' AND $4 AND 'us' = ANY(closed_markets)" in sql
    assert "BETWEEN $1::date - 10 AND $2 AND 'us' = ANY(closed_markets)" in stock._CLOSED_SQL


def test_stock_ticker_key(db):
    assert asyncio.run(stock.stock(" brk.b ", START, END)) == []
    assert db[0] == (stock._STOCK_SQL, ["BRK-B"], START, END, stock._CHECKED_TO)
    assert {b.ticker for b in asyncio.run(stock.stock(" aapl ", START, END))} == {"AAPL"}


def test_stock_default_end_is_today_in_eastern_time(db, monkeypatch):
    monkeypatch.setattr(stock, "today_et", lambda: date(2020, 9, 1))
    asyncio.run(stock.stock("AAPL", START))
    assert db[0] == (stock._STOCK_SQL, ["AAPL"], START, date(2020, 9, 1), stock._CHECKED_TO)


def test_stored_ticker_with_no_bar_in_the_range_gives_an_empty_list(db):
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # a stored ticker is not an unknown one
        assert asyncio.run(stock.stock("BRK-B", START, END)) == []
    assert db == [(stock._STOCK_SQL, ["BRK-B"], START, END, stock._CHECKED_TO)]


@pytest.mark.parametrize("ticker", ["ZZZZ", "", None, 5])
def test_unknown_ticker_raises(db, ticker):
    with pytest.raises(ValueError, match=r"^market.daily_prices has no ticker "):
        asyncio.run(stock.stock(ticker, START, END))
    assert [sql for sql, *_ in db] == [stock._STOCK_SQL]


def test_a_list_gives_one_flat_list_with_one_read(db):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        got = asyncio.run(stock.stock(["msft", " aapl "], START, END))
    assert [(b.ticker, b.date) for b in got] == [("AAPL", BARS[0]["date"]), ("AAPL", BARS[1]["date"]),
                                                 ("MSFT", BARS[1]["date"])]
    assert db == [(stock._STOCK_SQL, ["MSFT", "AAPL"], START, END, stock._CHECKED_TO)]


def test_a_list_names_each_unknown_ticker_in_one_warning_and_gives_the_other_bars(db):
    with pytest.warns(UserWarning) as caught:
        got = asyncio.run(stock.stock(["zzzz", "AAPL", "", "BRK.B"], START, END))
    assert [str(w.message) for w in caught] == [
        "market.daily_prices has no ticker 'zzzz', '': no bars for them"]  # not BRK-B: it is stored
    assert [b.ticker for b in got] == ["AAPL", "AAPL"]
    assert len(db) == 1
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
    week = asyncio.run(stock.stock("AAPL", date(2019, 12, 25), date(2020, 1, 1)))
    assert [(b.date.day, b.filled) for b in week] == [(25, True), (26, False), (27, False), (30, False), (31, False), (1, True)]
    with pytest.warns(UserWarning, match=r"^stock\(\) gives no prices on open days with no stored bar: ZZHOLE 1 day from 2024-06-20 to 2024-06-20$"):
        hole = asyncio.run(stock.stock("ZZHOLE", date(2024, 6, 20), date(2024, 6, 20)))
    assert [(b.close, b.filled) for b in hole] == [(None, False)]
    before, after = bars[1], bars[2]
    assert (before.split_factor, after.split_factor) == (Decimal("0.25"), 1)
    assert before.close is not None and after.close is not None  # no quote
    assert Decimal("0.8") < after.close / before.close < Decimal("1.2")  # no step on the day of the split
    assert after.dividend_return == 0 and after.price_return == round(after.close / before.close - 1, 10)
    assert bars[0].total_return is not None  # from the bar before the range
    both = asyncio.run(stock.stock(["MSFT", "AAPL"], date(2020, 6, 11), date(2020, 6, 16)))
    assert both == bars + asyncio.run(stock.stock("MSFT", date(2020, 6, 11), date(2020, 6, 16)))
    with pytest.warns(UserWarning, match=r"^stock\(\) gives no prices on days .*: ZZHOLD 2024-06-27 to 2024-06-28 \(2 days\)$"):
        held = asyncio.run(stock.stock("ZZHOLD", date(2024, 6, 27), date(2024, 7, 2)))
    assert [(b.date.day, b.close is None) for b in held] == [(27, True), (28, True), (1, False), (2, False)]
    with pytest.warns(UserWarning, match=r"^stock\(\) gives no adjusted_close, dividend_return .*: ZZRETURN 2024-06-28 to 2024-06-28 "):
        held = asyncio.run(stock.stock("ZZRETURN", date(2024, 6, 28), date(2024, 7, 2)))
    assert [(b.price_return is None, b.total_return is None) for b in held] == [(False, True), (False, True), (False, False)]
    newest = asyncio.run(stock.stock("MSFT", date(2026, 1, 1)))[-1]
    assert newest.split_factor == 1
    with pytest.raises(ValueError, match="market.daily_prices has no ticker"):
        asyncio.run(stock.stock("ZZZZ", date(2026, 1, 1)))
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(fred.fred("DFF", date(2026, 1, 1)))  # a read it does not replace must not reach prod


def _left(got):
    """The rows with a price. Each other row has nothing."""
    empty = [b for b in got if b.close is None]
    assert all(b.model_dump(exclude={"ticker", "date", "currency", "quote"}) == NO_BAR | {"filled": b.filled} for b in empty)
    return [(b.ticker, b.date) for b in got if b not in empty]


FRIDAY, MONDAY = BARS[0]["date"], BARS[1]["date"]
LEFT_OUT = "stock() gives no prices on days with a price or a split_factor that did not pass our checks: "
NO_RETURN = ("gives no adjusted_close, dividend_return and total_return on days where they did not pass our checks, "
             "and no dividend_return and total_return on the day after: ")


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
        assert _left(asyncio.run(stock.stock(["ZZA", "ZZB"], START, END))) == []
    assert [str(w.message) for w in caught] == [
        LEFT_OUT + "ZZA 2020-06-12 to 2020-06-15 (2 days), ZZB 2020-06-12 to 2020-06-15 (2 days)"]


def test_a_good_day_between_two_runs_stays_and_the_runs_are_named_apart(db, bad):
    bad |= {("ZZC", FRIDAY): "all", ("ZZC", date(2020, 6, 16)): "all"}
    with pytest.warns(UserWarning) as caught:
        assert _left(asyncio.run(stock.stock("ZZC", START, END))) == [("ZZC", MONDAY)]
    assert [str(w.message) for w in caught] == [
        LEFT_OUT + "ZZC 2020-06-12 to 2020-06-12 (1 day), ZZC 2020-06-16 to 2020-06-16 (1 day)"]


@pytest.mark.parametrize(("tickers", "quote"), [("ZZA", None), (["AAPL", "ZZZZ"], None), ("AAPL", "EUR")],
                         ids=["a held day", "an unknown ticker", "no rate"])
def test_each_warning_comes_on_each_call_also_through_sync(db, bad, fx, tickers, quote):
    bad["ZZA", FRIDAY] = "all"
    fx[1][:] = []
    with warnings.catch_warnings(record=True) as caught:
        warnings.resetwarnings()  # the filters of plain Python: the same text one time for each line
        for _ in range(3):
            sync.stock(tickers, START, END, quote=quote)
    assert len(caught) == 3 and len({str(w.message) for w in caught}) == 1
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # the filters of the user still apply
        sync.stock(tickers, START, END, quote=quote)


def test_the_warning_names_the_line_of_the_caller(db, bad):
    bad["ZZA", FRIDAY] = "all"

    async def caller():
        return await stock.stock("ZZA", START, END)

    async def caller_with_an_unknown_ticker():
        return await stock.stock(["AAPL", "ZZZZ"], START, END)

    for call in (caller, caller_with_an_unknown_ticker):
        with pytest.warns(UserWarning) as caught:
            asyncio.run(call())
        assert (caught[0].filename, caught[0].lineno) == (__file__, call.__code__.co_firstlineno + 1)


def test_a_ticker_with_no_day_left_gives_rows_with_no_prices_and_is_not_unknown(db, bad):
    bad |= {("ZZA", FRIDAY): "all", ("ZZA", MONDAY): "all"}
    with pytest.warns(UserWarning) as caught:
        got = asyncio.run(stock.stock("ZZA", START, END))
    assert _left(got) == [] and [b.date for b in got] == [FRIDAY, MONDAY]
    assert [str(w.message) for w in caught] == [LEFT_OUT + "ZZA 2020-06-12 to 2020-06-15 (2 days)"]
    assert db == [(stock._STOCK_SQL, ["ZZA"], START, END, stock._CHECKED_TO)]


def test_a_day_with_only_a_wrong_return_keeps_its_bar_with_no_total_return(db, bad):
    bad["ZZA", FRIDAY] = "return"
    with pytest.warns(UserWarning) as caught:
        got = asyncio.run(stock.stock("ZZA", START, END))
    assert [b.model_dump(exclude={"ticker", "quote", "quote_date", "filled"}) for b in got] == [
        {**ADJUSTED[0], "adjusted_close": None}, {**ADJUSTED[1], "dividend_return": None, "total_return": None}]
    assert [str(w.message) for w in caught] == ["stock() " + NO_RETURN + "ZZA 2020-06-12 to 2020-06-12 (1 day)"]


def test_the_one_warning_names_the_two_kinds_apart(db, bad):
    bad |= {("ZZA", FRIDAY): "all", ("ZZA", MONDAY): "return", ("ZZB", MONDAY): "return"}
    with pytest.warns(UserWarning) as caught:
        got = asyncio.run(stock.stock(["ZZA", "ZZB"], START, END))
    assert [(b.ticker, b.date, b.price_return, b.total_return) for b in got] == [
        ("ZZA", FRIDAY, None, None), ("ZZA", MONDAY, None, None), ("ZZB", FRIDAY, None, None), ("ZZB", MONDAY, Decimal("0.0049751244"), None)]
    assert [str(w.message) for w in caught] == [
        LEFT_OUT + "ZZA 2020-06-12 to 2020-06-12 (1 day); it " + NO_RETURN
        + "ZZA 2020-06-15 to 2020-06-15 (1 day), ZZB 2020-06-15 to 2020-06-15 (1 day)"]


def test_a_run_from_no_return_to_left_out_splits_on_the_day(db, bad):
    bad |= {("ZZA", FRIDAY): "return", ("ZZA", MONDAY): "all"}
    with pytest.warns(UserWarning) as caught:
        got = asyncio.run(stock.stock("ZZA", START, END))
    assert [(b.date, b.close, b.total_return) for b in got] == [(FRIDAY, ADJUSTED[0]["close"], None), (MONDAY, None, None)]
    assert [str(w.message) for w in caught] == [
        LEFT_OUT + "ZZA 2020-06-15 to 2020-06-15 (1 day); it " + NO_RETURN + "ZZA 2020-06-12 to 2020-06-12 (1 day)"]


FAULT = ("stock() gives no dividend_return and total_return on days where FMP's prices show a dividend below 0, or one that "
         "they take back within 3 trading days: ")
DAY1 = date(2020, 3, 2)  # a Monday


def dividends_of(monkeypatch, factors, close="100", gap=1, start=0, held=()):
    """The dividend_return in percent that stock() gives for these stored factors, with the same close on each day: one bar
    on each weekday from DAY1, or one each gap days."""
    days = [DAY1 + timedelta(i * gap) for i in range(3 * len(factors)) if gap > 1 or (DAY1 + timedelta(i)).weekday() < 5]
    bars = [{**BARS[1], **MARKS, "ticker": "ZZA", "date": d, "held": "all" if i in held else None, "total_return_factor": Decimal(f),
             **dict.fromkeys(("open", "high", "low", "close"), Decimal(close))}
            for i, (d, f) in enumerate(zip(days, factors, strict=False))]

    async def read(sql, *args):
        if sql == stock._CLOSED_SQL:  # each day with no bar: thus no day is missing
            return [{"date": d} for d in (DAY1 + timedelta(i) for i in range(days[-1].toordinal() - DAY1.toordinal())) if d not in days]
        assert sql == stock._STOCK_SQL
        _, start, end, _ = args
        around = timedelta(10)  # as the SQL does
        older = [b for b in bars if b["date"] < start - around][-1:]
        return [dict(b) for b in older + [b for b in bars if start - around <= b["date"] <= end + around]]

    monkeypatch.setattr(stock, "_read", read)
    monkeypatch.setattr(stock, "_SATURDAY", 7)  # the bars of a gap can be on a weekend
    got = [b for b in asyncio.run(stock.stock("ZZA", days[start], days[len(factors) - 1])) if b.date in days]
    assert all(b.price_return == 0 for b in got[1:] if b.price_return is not None)
    assert [b.total_return for b in got] == [b.dividend_return for b in got]
    stored = {b["date"]: b["close"] * b["total_return_factor"] for b in bars}
    assert all(b.adjusted_close in {None, stored[b.date]} for b in got)
    return [None if b.dividend_return is None else round(float(b.dividend_return) * 100, 2) for b in got]


@pytest.mark.parametrize("wrong", [["0.99"], ["0.81"], ["0.99", "0.81"], ["0.99"] * 3, ["0.903"]], ids=str)
def test_a_dividend_that_comes_back_within_3_days_is_none_with_a_warning(monkeypatch, wrong):
    with pytest.warns(UserWarning) as caught:
        got = dividends_of(monkeypatch, ["0.90"] * 5 + wrong + ["0.90"] * 5)
    assert got == [None] + [0] * 4 + [None] * (len(wrong) + 1) + [0] * 4  # the day after too: its step back is no dividend
    assert [str(w.message) for w in caught] == [FAULT + f"ZZA ({len(wrong) + 1} days)"]


@pytest.mark.parametrize(("factors", "want"), [
    (["0.90"] * 5 + ["1"] * 6, [0] * 4 + [10] + [0] * 5),  # it does not come back. The factor before is x (1 - 10 %)
    (["0.998"] * 5 + ["1"] * 6, [0] * 4 + [0.2] + [0] * 5),
    (["0.90"] * 5 + ["1"], [0] * 4 + [10]),  # the newest day: nobody knows yet
], ids=["a dividend", "a small dividend", "the newest day"])
def test_a_step_up_of_the_factor_is_the_dividend(monkeypatch, factors, want):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert dividends_of(monkeypatch, factors) == [None, *want]


@pytest.mark.parametrize(("factors", "want"), [
    (["0.90"] * 5 + ["0.81"] * 6, [0] * 4 + [None] + [0] * 5),
    (["0.90"] * 5 + ["1"] * 4 + ["0.90"] * 5, [0] * 4 + [10, 0, 0, 0, None] + [0] * 4),  # it comes back after 4 days
], ids=["down", "4 days"])
def test_a_dividend_cannot_be_below_0(monkeypatch, factors, want):
    with pytest.warns(UserWarning) as caught:
        assert dividends_of(monkeypatch, factors) == [None, *want]
    assert [str(w.message) for w in caught] == [FAULT + "ZZA (1 day)"]


def test_the_rounding_to_a_cent_is_not_a_dividend(monkeypatch):
    factors = ["0.400"] * 5 + ["0.404"] + ["0.400"] * 5  # with a close of 2.50, adjusted closes of 1.00 and 1.01: one cent
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert dividends_of(monkeypatch, factors, close="2.5") == [None] + [0] * 10
        # Closes of 5.00 with the adjusted closes 2.00, 2.02 and 2.01: a dividend of 1 % and the rounding. The last day is
        # as near to the first as two rounded closes can be, but the day between them is not wrong.
        factors = ["0.400"] * 5 + ["0.404"] + ["0.402"] * 5
        assert dividends_of(monkeypatch, factors, close="5") == [None] + [0] * 4 + [0.99] + [0] * 5


def test_a_day_that_is_near_to_one_side_is_not_marked(monkeypatch):
    # 0.4010 is as near to the 0.4000 before it as the rounding permits. Only the step to 0.3990 is a dividend below 0.
    with pytest.warns(UserWarning, match=r"ZZA \(1 day\)$"):
        got = dividends_of(monkeypatch, ["0.4000"] * 5 + ["0.4010"] + ["0.3990"] * 5, close="11")
    assert got == [None] + [0] * 5 + [None] + [0] * 4


def test_a_factor_that_jumps_up_and_down_loses_only_the_days_off_its_usual_level_and_the_day_after(monkeypatch):
    with pytest.warns(UserWarning, match=r"ZZA \(4 days\)$"):
        got = dividends_of(monkeypatch, ["0.90"] * 5 + ["0.99", "0.90", "0.90", "0.99", "0.90"] + ["0.90"] * 4)
    assert got == [None] + [0] * 4 + [None, None, 0, None, None] + [0] * 4


@pytest.mark.parametrize("start", range(5, 10))
def test_the_first_day_of_the_range_is_compared_with_the_days_before_it(monkeypatch, start):
    factors = ["0.90"] * 5 + ["0.99"] * 3 + ["0.90"] * 5
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        got = dividends_of(monkeypatch, factors, start=start)
    assert got == [None] * max(9 - start, 0) + [0] * min(4, 13 - start)


def test_the_first_day_of_the_range_has_its_return_also_after_a_long_time_with_no_bar(monkeypatch):
    assert dividends_of(monkeypatch, ["0.90", "1"], gap=60, start=1) == [10]


def test_days_far_apart_and_held_days_are_not_compared(monkeypatch):
    with pytest.warns(UserWarning, match=r"ZZA \(1 day\)$"):  # 12 days between the two equal ones: only the step down is wrong
        assert dividends_of(monkeypatch, ["0.90"] * 3 + ["1"] + ["0.90"] * 3, gap=6) == [None, 0, 0, 10, None, 0, 0]
    with pytest.warns(UserWarning) as caught:  # a wrong level of a held day says nothing about the days beside it
        assert dividends_of(monkeypatch, ["0.99", "0.90", "0.99", *["0.90"] * 5], held=(0, 2)) == [None] * 4 + [0] * 4
    assert len(caught) == 1 and "dividend below 0" not in str(caught[0].message)


def test_on_a_tie_between_two_levels_no_day_has_a_dividend(monkeypatch):
    with pytest.warns(UserWarning, match=r"ZZA \(3 days\)$"):  # 2 bars on each level: none is the usual one
        assert dividends_of(monkeypatch, ["0.9", "1", "0.9", "1"]) == [None] * 4


@pytest.mark.parametrize(("back", "held"), [(10, "short"), (11, None)])
def test_a_factor_that_comes_back_within_10_days_is_a_fault(back, held):
    rows = [{**BARS[1], **MARKS, "ticker": "ZZA", "date": DAY1 + timedelta(i), "total_return_factor": Decimal(f)}
            for i, f in ((0, "0.9"), (5, "1"), (back, "0.9"))]
    stock._hold_short_faults(rows)
    assert [r["held"] for r in rows] == [None, held, None]


def test_only_the_bars_within_10_days_say_which_level_is_the_usual_one(monkeypatch):
    # One bar each 4 days: the third day has 3 bars on 0.9 and 2 on 1 within 10 days. The later bars on 1 do not count.
    with pytest.warns(UserWarning, match=r"ZZA \(3 days\)$"):
        got = dividends_of(monkeypatch, ["0.9", "0.9", "1", "0.9", "1", *["1"] * 6], gap=4)
    assert got == [None, 0, None, None, None, *[0] * 6]


def test_each_ticker_has_its_own_level_and_its_own_number_of_days(monkeypatch):
    async def read(sql, *_):
        return [] if sql == stock._CLOSED_SQL else [{**BARS[1], **MARKS, "ticker": t, "date": DAY1 + timedelta(i), "total_return_factor": Decimal(f)}
                for t, factors in (("ZZA", "11211"), ("ZZB", "22122"), ("ZZC", "33333")) for i, f in enumerate(factors)]

    monkeypatch.setattr(stock, "_read", read)
    with pytest.warns(UserWarning) as caught:
        got = asyncio.run(stock.stock(["ZZA", "ZZB", "ZZC"], DAY1, DAY1 + timedelta(4)))
    assert [i for i, b in enumerate(got) if b.price_return is None] == [0, 5, 10]  # the first bar of each ticker
    assert [i for i, b in enumerate(got) if b.total_return is None] == [0, 2, 3, 5, 7, 8, 10]
    assert [str(w.message) for w in caught] == [FAULT + "ZZA (2 days), ZZB (2 days)"]


def returns_of(monkeypatch, *bars, start=0, listed=(), steps=(), **more):
    """price_return, dividend_return and total_return of stock("ZZA") in percent, for these stored (close, split_factor,
    total_return_factor, held), one bar on each day from DAY1. listed: the dividend of a day, as
    paid and adjusted. steps: the days before a step."""
    async def read(sql, *_):
        return [] if sql == stock._CLOSED_SQL else [{**BARS[1], "ticker": "ZZA", "date": DAY1 + timedelta(i), "held": held, "before_step": i in steps,
                 **{k: Decimal(dict(listed)[i][n]) if i in dict(listed) else None for n, k in enumerate(("listed", "adj_listed"))},
                 "split_factor": Decimal(split),
                 "total_return_factor": Decimal(total), **dict.fromkeys(("open", "high", "low", "close"), Decimal(close))}
                for i, (close, split, total, held) in enumerate(bars)]

    monkeypatch.setattr(stock, "_read", read)
    got = asyncio.run(stock.stock("ZZA", DAY1 + timedelta(start), DAY1 + timedelta(len(bars) - 1), **more))
    assert all(b.price_return + b.dividend_return == b.total_return for b in got if b.total_return is not None)
    return [tuple(None if x is None else round(float(x) * 100, 4) for x in (b.price_return, b.dividend_return, b.total_return))
            for b in got]


def test_the_returns_of_a_normal_day_a_dividend_day_and_a_split_day(monkeypatch):
    # 200 to 210 is 5 %. Then a dividend of 4.2 (2 % of 210) and a close of 205.8: the holder lost nothing. Then a 2:1 split
    # with a close of 105 in place of 102.9: 2.0408 %, with no step from the split.
    bars = ("200", "0.5", "0.98", None), ("210", "0.5", "0.98", None), ("205.8", "0.5", "1", None), ("105", "1", "1", None)
    want = [(5, 0, 5), (-2, 2, 0), (2.0408, 0, 2.0408)]
    assert returns_of(monkeypatch, *bars) == [(None, None, None), *want]
    assert returns_of(monkeypatch, *bars, start=1) == want  # the first day of the range has its returns


@pytest.mark.parametrize(("listed", "want"), [
    ("0.004", 0.2), (None, 0), ("0.4", 0), ("0", 0), ("2", 0),
], ids=["the list agrees", "no list", "the list is 100 times too high", "0", "the whole price"])
def test_a_listed_dividend_inside_the_rounding_is_taken_when_the_factor_agrees(monkeypatch, listed, want):
    # Closes of 2.00 with the adjusted closes 1.99 and 2.00: one cent is 0.5 %, more than the dividend.
    bars = ("2", "1", "0.995", None), ("2", "1", "0.995", None), ("2", "1", "1", None)
    got = returns_of(monkeypatch, *bars, listed=[(2, (listed, listed))] if listed else ())
    assert got[1:] == [(0, 0, 0), (0, want, want)]


def test_a_listed_dividend_is_exact_and_in_the_shares_of_its_day(monkeypatch):
    # The factor has a step of 1.015 % in place of 1 %: the list has no rounding. On the day of a 2:1 split, a dividend of 1 in
    # the new shares is 1 % of the close before, 200 in the old shares.
    bars = ("200", "0.5", "0.98985", None), ("99", "1", "1", None)
    assert returns_of(monkeypatch, *bars, listed=[(1, ("1", "1"))]) == [(None,) * 3, (-1, 1, 0)]
    # A list that does not agree: the factor stays the source.
    assert returns_of(monkeypatch, *bars, listed=[(1, ("2", "2"))]) == [(None,) * 3, (-1, 1.015, 0.015)]


def test_the_list_gives_two_amounts_and_the_factor_says_which_one_is_right(monkeypatch):
    # A 1:4 reverse split comes after these days: 0.04 as paid is 0.16 in the split-adjusted price of 8, and that is 2 %.
    # The factor shows 1.9 %, because of the rounding.
    bars = ("2", "4", "0.981", None), ("2", "4", "1", None)
    for paid in (("0.04", "0.04"), ("0.04", "0.16"), ("0.16", "0.16")):  # the splits of the list can be wrong or missing
        assert returns_of(monkeypatch, *bars, listed=[(1, paid)])[1] == (0, 2, 2)


def test_a_listed_dividend_on_a_day_that_comes_back_stays_only_when_the_factor_agrees(monkeypatch):
    bars = [("100", "1", f, None) for f in ("0.9", "0.9", "1", "0.9", "0.9")]
    for listed, want in (("10", 10), ("1", None)):
        with pytest.warns(UserWarning):
            got = returns_of(monkeypatch, *bars, listed=[(2, (listed, listed))])
        assert [x[1] for x in got] == [None, 0, want, None, 0]


def test_a_cent_is_larger_before_a_reverse_split(monkeypatch):
    # After 1 for 10, FMP's closes of 0.83, 0.84 and 0.83 are 8.3, 8.4 and 8.3: the factor moves by 1.2 % with no dividend.
    bars = [("1", "10", f, None) for f in ("0.83", "0.84", "0.83")]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert returns_of(monkeypatch, *bars)[1:] == [(0, 0, 0)] * 2
    with pytest.warns(UserWarning, match=r"ZZA \(2 days\)$"):  # with no split, a close of 10 has no such rounding
        assert returns_of(monkeypatch, *[("10", "1", f, None) for _, _, f, _ in bars])[1:] == [(0, None, None)] * 2
    # A forward split does not make the cent smaller: the split-adjusted close has cents too.
    bars = [("10", "0.25", f, None) for f in ("0.996", "1", "0.996")]
    assert returns_of(monkeypatch, *bars)[1:] == [(0, 0, 0)] * 2


def test_one_wrong_step_hides_the_adjusted_close_before_it_and_only_the_returns_of_its_day(monkeypatch):
    # The dividends of the second and the fourth day are right, and the step of the third day is wrong.
    bars = [("100", "1", f, None) for f in ("0.7", "0.8", "0.9", "1")]
    with pytest.warns(UserWarning) as caught:
        assert returns_of(monkeypatch, *bars, steps=(0, 1)) == [(None,) * 3, (0, 12.5, 12.5), (0, None, None), (0, 10, 10)]
        got = asyncio.run(stock.stock("ZZA", DAY1, DAY1 + timedelta(3)))
    assert [b.adjusted_close for b in got] == [None, None, 90, 100]
    assert str(caught[0].message) == (
        "stock() gives no adjusted_close on days before a dividend that did not pass our checks, and no dividend_return and "
        "total_return where such days start and on the day after them: ZZA 2020-03-02 to 2020-03-03 (2 days)")


def test_the_adjusted_close_gives_the_total_return_of_a_period_and_is_none_only_on_a_wrong_day(monkeypatch, fx):
    with pytest.warns(UserWarning):
        returns_of(monkeypatch, ("100", "1", "0.9", None), ("101", "1", "0.8", None), ("102", "1", "0.9", None), ("103", "1", "1", None))
        got = asyncio.run(stock.stock("ZZA", DAY1, DAY1 + timedelta(3)))
    assert [b.adjusted_close for b in got] == [90, None, Decimal("91.8"), 103]  # the second day is a short fault
    fx[1][:] = [_rate(DAY1 + timedelta(1), "0.8", "0.8")]
    with pytest.warns(UserWarning):
        got = asyncio.run(stock.stock("ZZA", DAY1, DAY1 + timedelta(3), quote="EUR"))
    assert [b.adjusted_close for b in got] == [None, None, Decimal("73.44"), Decimal("82.4")]  # no rate on the first day


@pytest.mark.parametrize(("held", "want"), [
    ((1, 3, 5, 6), "ZZA 2020-03-03 to 2020-03-03 (1 day), ZZA 2020-03-05 to 2020-03-05 (1 day), ZZA 2020-03-07 to 2020-03-08 (2 days)"),
    ((1, 3, 5, 7, 8), "ZZA 5 days between 2020-03-03 and 2020-03-10"),
], ids=["3 ranges", "4 ranges"])
def test_more_than_3_ranges_of_a_ticker_give_a_short_warning(monkeypatch, held, want):
    with pytest.warns(UserWarning) as caught:
        returns_of(monkeypatch, *[("100", "1", "1", "all" if i in held else None) for i in range(10)])
    assert [str(w.message) for w in caught] == [LEFT_OUT + want]


def test_the_day_after_a_bar_that_is_left_out_has_no_return(monkeypatch):
    with pytest.warns(UserWarning, match="gives no prices on days"):
        got = returns_of(monkeypatch, ("100", "1", "1", None), ("50", "1", "1", "all"), ("101", "1", "1", None), ("102.01", "1", "1", None))
    assert got == [(None,) * 3, (None,) * 3, (None,) * 3, (1, 0, 1)]


def test_a_wrong_factor_leaves_the_price_return_on_its_day_and_on_the_day_after(monkeypatch):
    with pytest.warns(UserWarning, match="on the day after: ZZA 2020-03-03 to 2020-03-03"):
        got = returns_of(monkeypatch, ("100", "1", "1", None), ("101", "1", "0.8", "return"), ("102.01", "1", "1", None),
                         ("103.0301", "1", "1", None))
    assert got == [(None,) * 3, (1, None, None), (1, None, None), (1, 0, 1)]


@pytest.mark.parametrize(("bars", "steps", "want"), [
    ((("50", "1", "1", "all"), ("100", "1", "1", None), ("101", "1", "1", None)), (), (None, None, None)),
    ((("100", "1", "0.8", "return"), ("101", "1", "1", None), ("102.01", "1", "1", None)), (), (1, None, None)),
    ((("100", "1", "0.8", None), ("101", "1", "1", None), ("102.01", "1", "1", None)), (0,), (1, None, None)),
], ids=["a bar that is left out", "a wrong total return", "a wrong step"])
def test_a_range_that_starts_on_the_day_after_a_hold_gives_a_warning(monkeypatch, bars, steps, want):
    with pytest.warns(UserWarning) as caught:
        assert returns_of(monkeypatch, *bars, start=1, steps=steps) == [want, (1, 0, 1)]
    assert [str(w.message) for w in caught] == [
        "stock() gives no total_return on a first day of the range that comes after days that did not pass our checks: "
        "ZZA 2020-03-03"]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert returns_of(monkeypatch, *bars, start=2, steps=steps) == [(1, 0, 1)]
    with pytest.warns(UserWarning) as caught:  # the days of the hold are in the range: the warning names them
        returns_of(monkeypatch, *bars, steps=steps)
    assert "first day of the range" not in str(caught[0].message)


def test_a_step_that_has_a_first_day_names_no_day_before_it(monkeypatch):
    bars = [("100", "1", f, None) for f in ("1.1", "0.9", "0.9", "1")]
    with pytest.warns(UserWarning) as caught:  # the range starts on the first day of the hold
        assert returns_of(monkeypatch, *bars, start=1, steps=(1, 2)) == [(0, None, None), (0, 0, 0), (0, None, None)]
    assert "where such days start" in str(caught[0].message) and "first day of the range" not in str(caught[0].message)


def test_a_quote_with_each_day_left_out_gives_no_prices_and_reads_no_rate(monkeypatch, fx):
    with pytest.warns(UserWarning, match="gives no prices on days"):
        assert returns_of(monkeypatch, *[("100", "1", "1", "all")] * 2, quote="EUR") == [(None,) * 3] * 2
    assert fx[0] == ["stored"]


def test_the_bar_before_can_have_another_currency(monkeypatch, fx):
    fx[1][:] = [_rate(DAY1, "0.8", "0.8"), _rate(DAY1 + timedelta(1), "0.9", "0.9")]

    async def read(sql, *_):
        return [] if sql == stock._CLOSED_SQL else [{**BARS[1], **MARKS, "ticker": "ZZA", "date": DAY1 + timedelta(i), "currency": c} for i, c in enumerate(("JPY", "USD"))]

    monkeypatch.setattr(stock, "_read", read)
    (got,) = asyncio.run(stock.stock("ZZA", DAY1 + timedelta(1), DAY1 + timedelta(1), quote="EUR"))
    assert got.price_return == Decimal("0.125")  # the made-up rates are the same for both currencies
    assert {c[0] for c in fx[0] if c != "stored"} == {"JPY", "USD"}


def test_the_returns_with_a_quote_are_from_the_prices_in_the_quote(monkeypatch, fx):
    # 100 USD at 0.80 is 80 EUR, and 102 USD at 0.90 is 91.8 EUR. The dividend of 1 USD is 0.90 EUR: 1.125 %.
    fx[1][:] = [_rate(DAY1 + timedelta(1), "0.8", "0.8"), _rate(DAY1 + timedelta(2), "0.9", "0.9")]
    bars = ("99", "1", "0.99", None), ("100", "1", "0.99", None), ("102", "1", "1", None)
    assert returns_of(monkeypatch, *bars, start=2, quote="EUR") == [(14.75, 1.125, 15.875)]
    assert ("USD", "EUR", DAY1 + timedelta(1) - timedelta(days=14), DAY1 + timedelta(2)) in fx[0]  # from the day before start
    with pytest.warns(UserWarning, match="^1 bars of ZZA have no EUR rate"):  # none on DAY1: the day after has no return
        assert returns_of(monkeypatch, *bars, quote="EUR") == [(None,) * 3, (None,) * 3, (14.75, 1.125, 15.875)]


def test_the_sql_marks_the_days_of_the_active_holds():
    # test_prod.py runs this SQL on made-up rows: the limits of a range, an overlap, a lifted row and the two parts.
    sql = " ".join(stock._STOCK_SQL.split())
    assert "CASE WHEN date <@ all_days THEN 'all' WHEN date <@ return_days THEN 'return' END AS held" in sql
    days = "range_agg(daterange(bad_from, first_good_day)) FILTER (WHERE part"
    assert (f"{days} NOT IN ('return', 'step')) AS all_days, {days} = 'return') AS return_days, "
            f"{days} = 'step') AS step_days") in sql
    assert "coalesce(date <@ step_days, false) AS before_step" in sql
    assert "d.dividend AS listed, coalesce(d.adj_dividend, d.dividend) AS adj_listed" in sql
    assert "LEFT JOIN market.dividends d ON d.ticker = bars.ticker AND d.ex_date = date AND" in sql
    assert "FROM market.price_holds WHERE lifted_on IS NULL AND ticker = ANY($1) GROUP BY ticker" in sql
    assert "reason" not in sql  # the proof is internal


TUESDAY, WEDNESDAY, THURSDAY = (MONDAY + timedelta(i) for i in (1, 2, 3))
MISSING = "stock() gives no prices on open days with no stored bar: "


def week_of(monkeypatch, bars, closed=(), start=FRIDAY, end=THURSDAY, **more):
    """stock("ZZA") for these stored bars, day -> (close, held), from Friday 2020-06-12 to Thursday 2020-06-18, and the
    texts of its warnings. Each row in short: the day, the close, filled."""
    async def read(sql, *_):
        if sql == stock._CLOSED_SQL:
            return [{"date": d} for d in closed]
        return [{**BARS[1], **MARKS, "ticker": "ZZA", "date": d, "held": held, "volume": 500,
                 **dict.fromkeys(("open", "high", "low", "close"), Decimal(close)), "high": Decimal(900)}
                for d, (close, held) in sorted(bars.items())]

    monkeypatch.setattr(stock, "_read", read)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        got = asyncio.run(stock.stock("ZZA", start, end, **more))
    return got, [(b.date, None if b.close is None else int(b.close), b.filled) for b in got], [str(w.message) for w in caught]


def test_a_closed_day_has_a_copy_of_the_last_close_and_the_return_after_it_does_not_change(monkeypatch):
    bars = {FRIDAY: (100, None), MONDAY: (110, None), THURSDAY: (121, None)}
    got, short, texts = week_of(monkeypatch, bars, closed=[TUESDAY, WEDNESDAY])
    assert (short, texts) == ([(FRIDAY, 100, False), (MONDAY, 110, False), (TUESDAY, 110, True), (WEDNESDAY, 110, True),
                               (THURSDAY, 121, False)], [])
    assert got[1].high == 900 and got[1].volume == 500
    zero = dict.fromkeys(("volume", *RETURNS), Decimal(0))
    for b in got[2:4]:
        assert b == got[1].model_copy(update={"date": b.date, "filled": True, "high": got[1].close, **zero})
    assert got[4].price_return == got[4].total_return == Decimal("0.1")


def test_a_range_that_starts_on_a_closed_day_or_ends_on_one_has_the_copy(monkeypatch):
    bars = {FRIDAY: (100, None), WEDNESDAY: (130, None)}
    for start, end in ((MONDAY, TUESDAY), (TUESDAY, TUESDAY)):
        _, short, texts = week_of(monkeypatch, bars, closed=[MONDAY, TUESDAY], start=start, end=end)
        assert (short, texts) == ([(d, 100, True) for d in (MONDAY, TUESDAY) if d >= start], [])
    # The closed day directly after the last bar has a copy, and the open day after it no row: the history ends there.
    assert week_of(monkeypatch, bars, closed=[MONDAY, TUESDAY, THURSDAY], end=THURSDAY + timedelta(4))[1:] == (
        [(FRIDAY, 100, False), (MONDAY, 100, True), (TUESDAY, 100, True), (WEDNESDAY, 130, False), (THURSDAY, 130, True)], [])
    monkeypatch.setattr(stock, "today_et", lambda: WEDNESDAY)  # no copy for a closed day of the future
    assert week_of(monkeypatch, bars, closed=[MONDAY, TUESDAY, THURSDAY])[1][-1] == (WEDNESDAY, 130, False)


def test_an_open_day_with_no_bar_has_a_row_with_no_prices_and_a_warning(monkeypatch):
    bars = {FRIDAY: (100, None), WEDNESDAY: (130, None), THURSDAY: (130, None)}
    got, short, texts = week_of(monkeypatch, bars, closed=[TUESDAY])  # a closed day after such a day has no prices too
    assert short == [(FRIDAY, 100, False), (MONDAY, None, False), (TUESDAY, None, True), (WEDNESDAY, 130, False), (THURSDAY, 130, False)]
    assert texts == [MISSING + "ZZA 1 day from 2020-06-15 to 2020-06-15"] and len(_left(got)) == 3
    assert got[3].price_return == Decimal("0.3")  # the return of the days together
    assert week_of(monkeypatch, bars)[2] == [MISSING + "ZZA 2 days from 2020-06-15 to 2020-06-16"]
    # The range is only a part of the hole: the bars outside it say that the history goes on. No warning for other days.
    assert week_of(monkeypatch, bars, start=TUESDAY, end=TUESDAY)[1:] == ([(TUESDAY, None, False)], [MISSING + "ZZA 1 day from 2020-06-16 to 2020-06-16"])
    assert week_of(monkeypatch, bars, start=TUESDAY, closed=[TUESDAY])[2] == []


def test_a_closed_day_after_a_day_that_did_not_pass_is_filled_with_no_prices(monkeypatch):
    bars = {FRIDAY: (100, None), MONDAY: (900, "all"), WEDNESDAY: (100, None)}
    for start in (FRIDAY, TUESDAY):
        short, texts = week_of(monkeypatch, bars, closed=[TUESDAY], start=start)[1:]
        assert short == [x for x in ((FRIDAY, 100, False), (MONDAY, None, False), (TUESDAY, None, True), (WEDNESDAY, 100, False)) if x[0] >= start]
        assert not [t for t in texts if MISSING in t]


def test_the_closed_days_after_a_last_bar_that_did_not_pass_are_filled_and_the_history_ends_there(monkeypatch):
    bars = {FRIDAY: (100, None), MONDAY: (900, "all")}
    assert week_of(monkeypatch, bars, closed=[TUESDAY, WEDNESDAY])[1] == [
        (FRIDAY, 100, False), (MONDAY, None, False), (TUESDAY, None, True), (WEDNESDAY, None, True)]
    # A range long after the last bar has no row, also when it starts on a closed day.
    assert week_of(monkeypatch, {FRIDAY: (100, None)}, closed=[WEDNESDAY], start=WEDNESDAY)[1] == []


def test_a_bar_on_a_closed_day_that_did_not_pass_gives_no_prices_and_no_copy(monkeypatch):
    # After _CHECKED_TO, the query gives the stored bars of closed days.
    bars = {FRIDAY: (100, None), MONDAY: (900, "all"), WEDNESDAY: (100, None)}
    _, short, texts = week_of(monkeypatch, bars, closed=[MONDAY, TUESDAY])
    assert short == [(FRIDAY, 100, False), (MONDAY, None, True), (TUESDAY, None, True), (WEDNESDAY, 100, False)]
    assert texts == [LEFT_OUT + "ZZA 2020-06-15 to 2020-06-15 (1 day)"]


def test_the_later_bar_says_only_that_the_history_goes_on(monkeypatch):
    # The query gives a bar long after the range. Its day, price, hold and factor change no row and no warning.
    bars = {FRIDAY: (100, None), MONDAY: (110, None)}
    want = [(FRIDAY, 100, False), (MONDAY, 110, False), (TUESDAY, None, False), (WEDNESDAY, None, False), (THURSDAY, None, False)]
    results = [week_of(monkeypatch, bars | {day: bar}) for day in (date(2020, 7, 15), date(2026, 1, 5))
               for bar in ((1, None), (900, "all"), (900, "return"))]
    assert all(r == results[0] for r in results) and results[0][1] == want
    assert week_of(monkeypatch, bars)[1] == want[:2]  # without it, the history ends


def test_a_closed_day_after_a_wrong_total_return_has_no_adjusted_close_and_a_return_of_0(monkeypatch):
    got = week_of(monkeypatch, {FRIDAY: (100, None), MONDAY: (110, "return"), WEDNESDAY: (110, None)}, closed=[TUESDAY])[0]
    assert (got[2].close, got[2].adjusted_close, got[2].total_return, got[2].filled) == (110, None, 0, True)


def test_a_stored_bar_on_a_closed_day_counts_when_the_query_gives_it(monkeypatch):
    # The query leaves it out up to _CHECKED_TO. After that day, the calendar is only a forecast.
    bars = {FRIDAY: (100, None), MONDAY: (105, None), TUESDAY: (110, None)}
    assert week_of(monkeypatch, bars, closed=[MONDAY])[1] == [(FRIDAY, 100, False), (MONDAY, 105, False), (TUESDAY, 110, False)]


def test_a_history_does_not_start_on_a_closed_day_or_a_weekend(monkeypatch):
    bars = {TUESDAY: (100, None), WEDNESDAY: (100, None)}
    assert week_of(monkeypatch, bars, closed=[MONDAY])[1] == [(TUESDAY, 100, False), (WEDNESDAY, 100, False)]
    bars = {FRIDAY: (100, None), FRIDAY + timedelta(1): (50, None), MONDAY: (100, None)}
    assert week_of(monkeypatch, bars)[1] == [(FRIDAY, 100, False), (MONDAY, 100, False)]


def test_a_closed_day_in_a_quote_is_the_converted_row_before_it(monkeypatch, fx):
    fx[1][:] = [_rate(FRIDAY, "0.8", "0.8"), _rate(MONDAY, "0.9", "0.9")]
    bars = {FRIDAY: (100, None), TUESDAY: (100, None)}
    got, _, texts = week_of(monkeypatch, bars, closed=[MONDAY], start=MONDAY, quote="EUR")
    assert [(b.date, b.open, b.high, b.close, b.quote_date, b.price_return) for b in got] == [
        (MONDAY, 80, None, 80, FRIDAY, 0), (TUESDAY, 90, None, 90, MONDAY, Decimal("0.125"))] and texts == []
    fx[1][:] = [_rate(TUESDAY, "0.9", "0.9")]  # no rate for the bar that is copied: no prices, and no return of 0
    got, _, texts = week_of(monkeypatch, bars, closed=[MONDAY], start=MONDAY, quote="EUR")
    assert [(b.open, b.close, b.total_return, b.filled) for b in got] == [(None, None, None, True), (90, 90, None, False)]
    assert texts == []  # the bar with no rate is before the range


def test_each_ticker_has_its_own_first_and_last_day(db, closed):
    closed += [TUESDAY]
    got = asyncio.run(stock.stock(["MSFT", "ZZA"], START, END))
    assert [(b.ticker, b.date, b.filled) for b in got] == [
        ("MSFT", MONDAY, False), ("MSFT", TUESDAY, True), ("ZZA", FRIDAY, False), ("ZZA", MONDAY, False), ("ZZA", TUESDAY, True)]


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
        (date(2020, 6, 12), Decimal("84.021"), None, None, Decimal("85.425"), "EUR", date(2020, 6, 12)),
        (date(2020, 6, 15), Decimal("85.425"), None, None, Decimal("85.85"), "EUR", date(2020, 6, 12))]  # the carry
    assert [(b.volume, b.split_factor, b.currency) for b in got] == [
        (r["volume"], r["split_factor"], "USD") for r in ADJUSTED]
    first = BARS[0]["date"]  # the rates start at the first bar
    assert fx[0] == ["stored", ("USD", "EUR", first - timedelta(days=14), END)]
    assert db == [(stock._STOCK_SQL, ["AAPL"], START, END, stock._CHECKED_TO)]


def test_a_quote_leaves_out_the_same_days(db, bad, fx):
    bad["ZZA", FRIDAY] = "all"
    with pytest.warns(UserWarning, match="^" + LEFT_OUT.replace("(", r"\(").replace(")", r"\)")):
        got = asyncio.run(stock.stock("ZZA", START, END, quote="EUR"))
    assert _left(got) == [("ZZA", MONDAY)] and [b.quote for b in got] == ["EUR", "EUR"]
    bad["ZZA", FRIDAY] = "return"
    with pytest.warns(UserWarning, match=re.escape(NO_RETURN)):
        got = asyncio.run(stock.stock("ZZA", START, END, quote="EUR"))
    assert [(b.date, b.close is None, b.price_return is None, b.total_return) for b in got] == [
        (FRIDAY, False, True, None), (MONDAY, False, False, None)]


def test_a_bar_before_the_first_rate_stays_with_no_prices_and_a_warning(db, fx):
    fx[1][:] = [_rate(date(2020, 6, 15), "0.86", "0.87")]
    with pytest.warns(UserWarning, match="^1 bars of AAPL have no EUR rate in the 7 days up to their date"):
        got = asyncio.run(stock.stock("AAPL", START, END, quote="EUR"))
    assert [(b.date, b.open, b.close, b.quote_date, b.volume) for b in got] == [
        (date(2020, 6, 12), None, None, None, 4000000),
        (date(2020, 6, 15), Decimal("86.43"), Decimal("87.87"), date(2020, 6, 15), None)]


def test_the_warning_of_a_list_names_each_ticker_with_no_rate_one_time(db, fx):
    fx[1][:] = []
    with pytest.warns(UserWarning, match="^3 bars of AAPL, MSFT have no EUR rate in the 7 days up to their date"):
        got = asyncio.run(stock.stock(["AAPL", "MSFT"], START, END, quote="EUR"))
    assert [(b.ticker, b.close) for b in got] == [("AAPL", None), ("AAPL", None), ("MSFT", None)]


def test_a_bar_already_in_the_quote_is_not_converted(db, fx):
    got = asyncio.run(stock.stock("AAPL", START, END, quote="usd"))
    assert [b.model_dump() for b in got] == [
        {"ticker": "AAPL", **b, "quote": "USD", "quote_date": None, "filled": False} for b in ADJUSTED]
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
        (date(2020, 6, 12), Decimal("85.425"), date(2020, 6, 5), 4000000), (date(2020, 6, 15), None, None, None)]
