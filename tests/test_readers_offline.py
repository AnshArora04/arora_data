"""Reader guard rails that need no database."""
import asyncio
import contextlib
import re
import types
import warnings
from datetime import date

import pytest

from arora_data import _readers, catalog, crypto, forex, index

START, END = date(2026, 1, 1), date(2026, 1, 31)


class CaptureConn:
    def __init__(self):
        self.rows = 0
        self.sql = self.args = None

    @contextlib.asynccontextmanager
    async def transaction(self, readonly=False):
        assert readonly
        yield

    async def execute(self, sql):
        pass

    async def fetch(self, sql, *args):
        self.sql, self.args = sql, args
        return [{"date": START, "value": None, "units": None, "frequency": None}] * self.rows


@pytest.fixture
def conn(monkeypatch):
    conn = CaptureConn()

    @contextlib.asynccontextmanager
    async def fake_connection():
        yield conn

    monkeypatch.setattr(_readers, "connection", fake_connection)
    return conn


@pytest.fixture
def no_connect(monkeypatch):
    def fail():
        raise AssertionError("connected to the database")

    monkeypatch.setattr(_readers, "connection", fail)


def test_reader_tables_cover_every_series_table_once():
    assert set(_readers._PRICE_TABLES) | set(_readers._VALUE_TABLES) == set(catalog.SERIES)
    assert not set(_readers._PRICE_TABLES) & set(_readers._VALUE_TABLES)


@pytest.mark.parametrize(
    "call",
    [
        lambda: _readers._read_prices("market.price_history", "AAPL", START, END),
        lambda: _readers._read_prices("macro.observations", "DGS10", START, END),
        lambda: _readers._read_prices("forex.prices; DROP TABLE x", "EURUSD", START, END),
        lambda: _readers._read_prices("forex.prices", "EURUSD", END, START),
        lambda: _readers._read_values("forex.prices", "EURUSD", START, END),
        lambda: _readers._read_values("indicators.bls", "X", START, END),
        lambda: _readers._read_values("macro.observations", "DGS10", START, END, dataset="x"),
        lambda: _readers._read_values("macro.observations", "DGS10", END, START),
    ],
)
def test_bad_input_rejected_before_connecting(call, no_connect):
    with pytest.raises(ValueError):
        asyncio.run(call())


def test_prices_pass_values_as_parameters(conn):
    asyncio.run(_readers._read_prices("forex.prices", "USDCAD", START, END))
    assert "USDCAD" not in conn.sql and "2026" not in conn.sql
    assert conn.args == ("USDCAD", START, END)
    assert conn.sql.endswith("WHERE symbol = $1 AND date >= $2 AND date <= $3 ORDER BY date")
    assert conn.sql.startswith("SELECT date, open, high, low, close, volume, NULL::text AS currency FROM forex.prices ")


def test_a_filter_on_the_module_of_the_caller_applies():
    with warnings.catch_warnings(record=True) as caught:
        warnings.resetwarnings()
        warnings.filterwarnings("ignore", module=f"{re.escape(__name__)}$")  # as in: python -W ignore::UserWarning:my_module
        _readers._warn("text", 1)
        warnings.resetwarnings()
        _readers._warn("text", 1)
    assert len(caught) == 1


@pytest.mark.parametrize("table", ["commodities.prices", "crypto.prices", "equity_indexes.prices", "forex.prices"])
def test_each_price_table_is_read_from_itself(conn, table):
    asyncio.run(_readers._read_prices(table, "X", START, END))
    assert f" FROM {table} WHERE symbol = $1 " in conn.sql


def test_no_price_row_has_the_average_price_of_fmp():
    for row in (_readers.PriceBar, crypto.CryptoBar, forex.FxBar, index.IndexBar):
        assert "vwap" not in row.model_fields  # mostly the plain average of open, high, low and close


def test_commodity_prices_read_currency(conn):
    asyncio.run(_readers._read_prices("commodities.prices", "GCUSD", START, END))
    assert conn.sql.startswith("SELECT date, open, high, low, close, volume, currency::text AS currency "
                               "FROM commodities.prices ")


def test_indicator_values_filter_on_the_whole_index_prefix(conn):
    asyncio.run(_readers._read_values("indicators.census_intltrade", "X", START, END, dataset="exports"))
    assert conn.args == ("census", "exports", "X", START, END)
    assert conn.sql.startswith("SELECT date, value, units, frequency FROM indicators.census_intltrade ")
    assert conn.sql.endswith("WHERE provider = $1 AND dataset = $2 AND series_id = $3 AND date >= $4 AND date <= $5 ORDER BY date")


def test_macro_values(conn):
    asyncio.run(_readers._read_values("macro.observations", "GDP", START, END))
    assert conn.args == ("GDP", START, END)
    assert conn.sql.startswith("SELECT date, value, units, frequency FROM macro.observations ")
    assert "WHERE series_id = $1 AND date >= $2" in conn.sql



@pytest.mark.parametrize("given,stored", [(" brk.b ", "BRK-B"), ("aapl", "AAPL"), ("BF-B", "BF-B"), (None, None),
                                          (5, None)])
def test_ticker_is_the_stored_form(given, stored):
    assert _readers._ticker(given) == stored


def test_read_gives_each_row_as_a_dict_and_sends_the_args(conn, monkeypatch):
    async def records(sql, *args):  # asyncpg gives read-only records, not dicts
        conn.sql, conn.args = sql, args
        return [types.MappingProxyType({"ticker": "AAPL", "n": i}) for i in range(2)]

    monkeypatch.setattr(conn, "fetch", records)
    rows = asyncio.run(_readers._read("SELECT $1, $2", "AAPL", 3))
    assert rows == [{"ticker": "AAPL", "n": 0}, {"ticker": "AAPL", "n": 1}]
    assert all(type(r) is dict for r in rows)
    assert (conn.sql, conn.args) == ("SELECT $1, $2", ("AAPL", 3))


@pytest.mark.parametrize("frequency, latest, last_fresh_day", [
    ("daily", date(2026, 11, 6), date(2026, 11, 23)),       # Friday: next Monday 11-09, + 10 business days
    ("daily", date(2026, 11, 4), date(2026, 11, 19)),       # Wednesday: next Thursday 11-05, + 10 business days
    ("daily", date(2026, 11, 5), date(2026, 11, 22)),       # Thursday: Friday 11-06 + 10 business days + the weekend
    ("weekly", date(2026, 11, 4), date(2026, 12, 26)),      # the next week ends 11-11: + 45 days
    ("monthly", date(2026, 10, 1), date(2027, 2, 28)),      # the next month ends 2026-11-30: + 90 days
    ("monthly", date(2026, 10, 15), date(2027, 2, 28)),     # any day of the month has the same next month
    ("monthly", date(2026, 1, 31), date(2026, 5, 29)),      # the next month of 01-31 ends 02-28: + 90 days
    ("monthly", date(2028, 1, 1), date(2028, 5, 29)),       # 2028-02-29 (a leap year) + 90 days
    ("quarterly", date(2026, 7, 1), date(2027, 4, 30)),     # the next quarter ends 2026-12-31: + 120 days
    ("quarterly", date(2026, 8, 1), date(2027, 4, 30)),     # a month inside the quarter has the same next quarter
    ("quarterly", date(2026, 10, 1), date(2027, 7, 29)),    # the next quarter ends 2027-03-31: + 120 days
    ("annual", date(2025, 1, 1), date(2028, 6, 30)),        # the next year ends 2026-12-31: + 18 months
    ("annual", date(2025, 9, 30), date(2028, 6, 30)),       # a fiscal year end (FRED FYOINT): 12-31 of the next year
])
def test_overdue_is_true_from_the_day_after_the_next_period_end_plus_its_lag(frequency, latest, last_fresh_day):
    assert _readers._overdue(latest, frequency, last_fresh_day) is False
    assert _readers._overdue(latest, frequency, date.fromordinal(last_fresh_day.toordinal() + 1)) is True


@pytest.mark.parametrize("latest, frequency", [(None, "monthly"), (date(2026, 1, 1), "point_in_time"),
                                               (date(2026, 1, 1), None), (date(2026, 1, 1), "semiannual")])
def test_overdue_is_none_without_a_value_or_a_known_frequency(latest, frequency):
    assert _readers._overdue(latest, frequency, date(2030, 1, 1)) is None


@pytest.mark.parametrize("frequency, latest, end", [
    ("daily", date(2026, 11, 6), date(2026, 11, 6)), ("weekly", date(2026, 11, 4), date(2026, 11, 4)),
    ("monthly", date(2026, 2, 10), date(2026, 2, 28)), ("monthly", date(2026, 12, 1), date(2026, 12, 31)),
    ("quarterly", date(2026, 1, 1), date(2026, 3, 31)), ("quarterly", date(2026, 6, 1), date(2026, 6, 30)),
    ("quarterly", date(2026, 11, 15), date(2026, 12, 31)), ("annual", date(2026, 1, 1), date(2026, 12, 31)),
])
def test_period_end_is_the_last_day_of_the_period_of_the_stored_date(frequency, latest, end):
    assert _readers._period_end(latest, frequency) == end


@pytest.mark.parametrize("series_id, frequency, latest, last_fresh_day", [
    ("WRMFNS", "weekly", date(2026, 11, 2), date(2027, 1, 8)),                            # 11-09 + 60 days, not 45
    ("Q.U2._T.N._TR.TVAL.4D0.TB.N.IX", "quarterly", date(2026, 4, 1), date(2027, 3, 29)),   # 2026-09-30 + 180 days
    ("Q.U2.EUR.4F.CR.DCGDPG.RO", "quarterly", date(2026, 4, 1), date(2027, 3, 29)),         # the same
    ("DEXCHUS", "daily", date(2026, 12, 11), date(2027, 1, 11)),            # Mon 12-14 + 20 business days, not 10
    ("D.U2.EUR.4F.KR.DFR.LEV", "daily", date(2026, 12, 11), date(2027, 1, 11)),  # the same
    ("DCOILWTICO", "daily", date(2026, 12, 11), date(2027, 1, 11)),        # EIA: the same
    ("DHHNGSP", "daily", date(2026, 12, 11), date(2027, 1, 11)),           # EIA: the same
])
def test_a_series_with_a_release_lag_has_its_own_margin(series_id, frequency, latest, last_fresh_day):
    after = date.fromordinal(last_fresh_day.toordinal() + 1)
    assert _readers._overdue(latest, frequency, last_fresh_day, series_id) is False
    assert _readers._overdue(latest, frequency, after, series_id) is True
    assert _readers._overdue(latest, frequency, last_fresh_day) is True  # without the id: the margin of its frequency


@pytest.mark.parametrize("frequency, latest, end", [
    ("daily", date(2026, 11, 6), date(2026, 11, 9)), ("daily", date(2026, 11, 7), date(2026, 11, 9)),
    ("daily", date(2026, 11, 4), date(2026, 11, 5)), ("weekly", date(2026, 11, 4), date(2026, 11, 11)),
    ("monthly", date(2026, 1, 31), date(2026, 2, 28)), ("monthly", date(2026, 12, 1), date(2027, 1, 31)),
    ("quarterly", date(2026, 7, 1), date(2026, 12, 31)), ("quarterly", date(2026, 12, 1), date(2027, 3, 31)),
    ("annual", date(2026, 1, 1), date(2027, 12, 31)), ("annual", date(2025, 9, 30), date(2026, 12, 31)),
])
def test_next_period_end_is_the_last_day_of_the_period_after_the_stored_one(frequency, latest, end):
    assert _readers._next_period_end(latest, frequency) == end


def test_the_deadline_is_the_last_fresh_day_and_none_without_a_rule():
    assert _readers._deadline(date(2026, 7, 1), "quarterly") == date(2027, 4, 30)
    assert _readers._deadline(date(2026, 4, 1), "quarterly", "Q.U2.EUR.4F.CR.DCGDPG.RO") == date(2027, 3, 29)
    assert _readers._deadline(None, "monthly") is None
    assert _readers._deadline(date(2026, 1, 1), "point_in_time") is None


def test_stale_series_gives_the_series_id_to_the_rule_thus_a_release_lag_works_in_every_module(monkeypatch):
    def one(series_id):
        return _readers.IndicatorSeries(series_id=series_id, dataset="x/y", name=None, units=None, frequency="weekly",
                                        category=None, first_date=None, latest_date=date(2026, 11, 2))

    async def stored(sql):
        return [one("WRMFNS"), one("OTHER")]

    monkeypatch.setattr(_readers, "_indicator_series", stored)
    monkeypatch.setitem(_readers._RELEASE_LAG, "WRMFNS", (60, "test"))
    # 2027-01-08 is inside the 60-day lag of the id, and after the 45-day lag of a weekly series.
    monkeypatch.setattr(_readers, "today_et", lambda: date(2027, 1, 8))
    assert [(s.series_id, s.stale) for s in asyncio.run(_readers._stale_series("sql"))] == [
        ("WRMFNS", False), ("OTHER", True)]
