"""Tiny read-only checks against prod. Skipped when there is no login."""
import itertools
import json
import math
import os
import re
import warnings
from collections import Counter
from datetime import date, time, timedelta
from decimal import Context, Decimal

import pytest

from arora_data import _damodaran, _db, _fxconv, _readers, usa_bea, usa_bls, catalog, usa_census, commodities, crypto, damodaran_editions, dbnomics, usa_eia, filing_numbers, usa_filings, forex, fred, holdings, usa_ici, index, usa_industry, insider, usa_nyfed, usa_ofr, ownership, series, sync, usa_treasury, usa_treasury_curve, usa_treasury_fiscal, usa_usda
from arora_data._form345 import raw_xml_url
from arora_data.dates import EASTERN, today_et
from arora_data import cftc_cot
from arora_data import stock  # market
from arora_data import dividends  # market
from arora_data import splits  # market
from arora_data import sector  # market
from arora_data import valuation  # market
from arora_data import enterprise_values  # market

pytestmark = pytest.mark.skipif(not _db._found_dsn(), reason="no login")

_INDEX_COLUMNS_SQL = """
SELECT ARRAY(SELECT a.attname::text FROM unnest(x.indkey) WITH ORDINALITY k(n, o)
               JOIN pg_attribute a ON a.attrelid = x.indrelid AND a.attnum = k.n ORDER BY k.o) AS cols
  FROM pg_index x JOIN pg_class c ON c.oid = x.indrelid JOIN pg_namespace s ON s.oid = c.relnamespace
 WHERE s.nspname = $1 AND c.relname = $2 AND x.indisvalid AND x.indpred IS NULL
"""


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def live_tables(schema):
    return {r["name"] for r in query(catalog._LIST_TABLES_SQL, schema)}


def warned(fn, *args, **kwargs):
    """The rows of one call and the text of each warning that it gave."""
    with warnings.catch_warnings(record=True) as caught:
        rows = fn(*args, **kwargs)
    return rows, [str(w.message) for w in caught]


def test_session_is_readonly_user_in_read_only_transaction():
    row = query("SELECT current_user::text AS who, current_setting('transaction_read_only') AS ro")[0]
    assert (row["who"], row["ro"]) == ("readonly_user", "on")


def test_every_selected_column_exists():
    selected = {(t, date_col) for t, (_, date_col) in catalog.TABLES.items() if date_col}
    for t, (key_col, name_col) in catalog.SERIES.items():
        selected |= {(t, key_col), (t, "date")}
        if name_col:
            selected.add((t, name_col))
    rows = query(
        "SELECT table_schema || '.' || table_name AS t, column_name::text AS c "
        "FROM information_schema.columns WHERE table_schema = ANY($1)",
        list(catalog.SCHEMAS),
    )
    assert selected - {(r["t"], r["c"]) for r in rows} == set()


def test_described_tables_match_prod():
    live = {f"{s}.{t}" for s in catalog.SCHEMAS for t in live_tables(s)}
    assert live ^ set(catalog.TABLES) == set()


@pytest.mark.parametrize("table", sorted(catalog.SERIES))
def test_series_table_returns_rows(table):
    # A table with row-level security and no policy returns 0 rows with no error (#201).
    # table is a SERIES constant.
    assert query(f"SELECT 1 FROM {table} LIMIT 1"), f"{table} returned no rows: empty or RLS-blocked"


@pytest.mark.parametrize("table", sorted(catalog.SERIES))
def test_series_reads_are_index_backed(table):
    # A series read filters on these columns, then a date range; an index must start with them in this order.
    schema, name = table.split(".")
    key_col = catalog.SERIES[table][0]
    filters = ["provider", "dataset", key_col] if schema == "indicators" else [key_col]
    indexes = [r["cols"] for r in query(_INDEX_COLUMNS_SQL, schema, name)]
    assert any(cols[: len(filters) + 1] == [*filters, "date"] for cols in indexes), indexes


async def _pick(table):
    # One real series in the table and its latest date, both read through the index.
    key_col = catalog.SERIES[table][0]
    provider = _readers._VALUE_TABLES.get(table)
    async with _db.connection() as conn:
        if provider:
            pick = f"SELECT dataset, series_id AS key FROM {table} WHERE provider = $1 ORDER BY dataset, series_id LIMIT 1"
            row = (await _db.fetch(conn, pick, provider))[0]
            latest_sql = f"SELECT max(date) AS d FROM {table} WHERE provider = $1 AND dataset = $2 AND series_id = $3"
            latest = (await _db.fetch(conn, latest_sql, provider, row["dataset"], row["key"]))[0]["d"]
        else:
            row = (await _db.fetch(conn, f"SELECT {key_col} AS key, NULL::text AS dataset FROM {table} ORDER BY 1 LIMIT 1"))[0]
            latest_sql = f"SELECT max(date) AS d FROM {table} WHERE {key_col} = $1"
            latest = (await _db.fetch(conn, latest_sql, row["key"]))[0]["d"]
    return row["key"], row["dataset"], latest


async def _read_latest_year(table):
    key, dataset, latest = await _pick(table)
    start = latest - timedelta(days=365)
    if table in _readers._PRICE_TABLES:
        rows = await _readers._read_prices(table, key, start, latest)
    else:
        rows = await _readers._read_values(table, key, start, latest, dataset=dataset)
    return rows, latest


@pytest.mark.parametrize("table", sorted(catalog.SERIES))
def test_reader_returns_a_real_series(table):
    rows, latest = sync._sync(_read_latest_year)(table)
    assert rows and rows[-1].date == latest
    assert [r.date for r in rows] == sorted({r.date for r in rows})
    model = _readers.PriceBar if table in _readers._PRICE_TABLES else _readers.Value
    assert all(type(r) is model for r in rows)
    sample = rows[-1].close if model is _readers.PriceBar else rows[-1].value
    assert sample is None or type(sample) is Decimal


@pytest.mark.parametrize("table", sorted(catalog.SERIES))
def test_check_fresh_matches_the_latest_row(table):
    key, dataset, latest = sync._sync(_pick)(table)
    frequency = None if table in _readers._VALUE_TABLES else "daily"
    result = sync.check_fresh(series.Series(table, key, dataset, frequency), today=latest)
    assert (result.latest_date, result.age_days) == (latest, 0)


def test_partition_children_are_hidden():
    names = live_tables("market")
    assert "price_history" in names
    assert not any(n.startswith("price_history_20") for n in names)


def test_list_schemas():
    assert {s.name for s in sync.list_schemas()} == set(catalog.SCHEMAS)


def test_list_tables():
    tables = {t.name: t for t in sync.list_tables("macro")}
    observations = tables["observations"]
    assert observations.description and observations.row_estimate
    assert observations.latest_date is not None


def test_list_columns():
    columns = {c.name: c for c in sync.list_columns("macro", "observations")}
    assert {"series_id", "date", "value", "series_name"} <= set(columns)
    assert columns["series_id"].nullable is False and columns["value"].nullable is True


def test_list_columns_unknown_table():
    with pytest.raises(ValueError):
        sync.list_columns("macro", "no_such_table")


def test_list_series():
    series = sync.list_series("macro", "observations")
    assert len(series) > 5
    assert [s.key for s in series] == sorted(s.key for s in series)
    assert all(s.latest_date for s in series) and any(s.description for s in series)
    assert all(s.dataset is None for s in series)


def test_list_series_keeps_datasets_apart():
    series = sync.list_series("indicators", "census_intltrade")
    pairs = [(s.key, s.dataset) for s in series]
    assert len(pairs) == len(set(pairs))
    assert len({s.key for s in series}) < len(pairs)


def _last_days(n):
    end = today_et()
    return end - timedelta(days=n), end


def test_forex_stored_pair_matches_the_table():
    start, end = _last_days(10)
    rows = sync.forex("USD", "CAD", start, end)
    bars = sync._sync(_readers._read_prices)("forex.prices", "USDCAD", start, end)
    assert rows and [(r.date, r.route, r.close, r.high) for r in rows] == [(b.date, "stored", b.close, b.high) for b in bars]


def test_forex_inverse_is_one_over_the_stored_pair():
    start, end = _last_days(10)
    usd_cad, cad_usd = sync.forex("USD", "CAD", start, end), sync.forex("CAD", "USD", start, end)
    flip = Context(prec=forex.SIG_DIGITS).divide
    assert cad_usd and [(r.date, r.route, r.close, r.high, r.volume) for r in cad_usd] == [
        (r.date, "inverted", flip(1, r.close), flip(1, r.low), r.volume) for r in usd_cad
    ]


async def _cross_without_stored(pair, start, end):
    stored = {s.key for s in await catalog.list_series("forex", "prices")} - {pair}
    route, legs = forex._plan(pair[:3], pair[3:], stored)
    read = {s: await _readers._read_prices("forex.prices", s, start, end) for s, _ in legs}
    usd = {s: forex._usd_per(read[s], flip) for s, flip in legs}
    return route, forex._bars(pair, route, legs, read, usd)


def test_forex_cross_tracks_the_stored_cross():
    # EURGBP is stored, so crossing it through EURUSD and GBPUSD must land close to it on every shared day.
    start, end = _last_days(365)
    route, crossed = sync._sync(_cross_without_stored)("EURGBP", start, end)
    stored = {r.date: r for r in sync.forex("EUR", "GBP", start, end)}
    shared = [r for r in crossed if r.date in stored]
    assert route == "crossed" and len(shared) > 200
    assert max(abs(r.close / stored[r.date].close - 1) for r in shared) < Decimal("0.01")
    assert max(abs(r.open / stored[r.date].open - 1) for r in shared) < Decimal("0.01")


def test_forex_crosses_two_new_usd_legs():
    rows = sync.forex("BRL", "INR", *_last_days(10))
    assert rows and {r.route for r in rows} == {"crossed"} and all(r.close > 0 for r in rows)


def test_forex_rejects_a_currency_with_no_usd_pair():
    with pytest.raises(ValueError, match="XAU has no stored USD pair"):
        sync.forex("XAU", "USD", *_last_days(10))


def test_forex_stored_symbols_match_the_series_list():
    assert sync._sync(forex._stored)() == {s.key for s in sync.list_series("forex", "prices")}


def test_forex_all_returns_every_pair_once():
    stored = {s.key for s in sync.list_series("forex", "prices")}
    rows = sync.forex("ALL", "ALL", *_last_days(7))
    pairs = {r.pair: r.route for r in rows}
    n = len(forex._currencies(stored))
    assert len(pairs) == n * (n - 1) // 2
    assert {p for p, route in pairs.items() if route == "stored"} == stored
    assert "inverted" not in pairs.values()


@pytest.mark.parametrize("code, cents", [("GC", 1), ("ZC", 100)])
def test_commodities_usd_is_the_table_in_dollars(code, cents):
    start, end = _last_days(10)
    rows = sync.commodities(code, start, end)
    bars = sync._sync(_readers._read_prices)("commodities.prices", commodities.COMMODITIES[code][0], start, end)
    assert rows and [(r.date, r.route, r.open * cents, r.high * cents, r.low * cents, r.close * cents) for r in rows] == [
        (b.date, "stored", b.open, b.high, b.low, b.close) for b in bars]


def test_commodities_in_eur_are_usd_times_forex():
    start, end = _last_days(30)
    usd = {r.date: r.close for r in sync.commodities("GC", start, end) if r.close is not None}  # stored: all
    rate = {r.date: r.close for r in sync.forex("USD", "EUR", start - commodities.FX_LOOKBACK, end)}
    eur = sync.commodities("GC", start, end, "eur")
    times = Context(prec=forex.SIG_DIGITS).multiply
    assert eur and [r.close for r in eur] == [times(usd[r.date], rate[r.quote_date]) for r in eur]
    assert all(r.quote_date <= r.date for r in eur) and sum(r.quote_date == r.date for r in eur) > len(eur) / 2


def _usdars_hole():
    """The last bar before the longest hole of forex.prices USDARS, and the first bar after it. Found with a query: no
    stored date is named in this public file."""
    (row,) = query("SELECT date, nxt FROM (SELECT date, lead(date) OVER (ORDER BY date) AS nxt FROM forex.prices"
                   " WHERE symbol = 'USDARS') g WHERE nxt IS NOT NULL ORDER BY nxt - date DESC LIMIT 1")
    return row["date"], row["nxt"]


def test_commodities_carry_a_rate_7_days_at_most_over_the_usdars_hole():
    last, nxt = _usdars_hole()
    assert nxt - last > timedelta(days=150)  # a hole of more than a year (Coverage main_forex N1)
    with pytest.warns(UserWarning, match="rows have no ARS rate in the 7 days up to their date"):
        rows = sync.commodities("GC", last - timedelta(days=2), last + timedelta(days=27), "ars")
    carried = [r for r in rows if r.close is not None]
    gap = [r for r in rows if r.close is None]
    assert carried and gap and {r.route for r in rows} == {"crossed"}
    assert all(r.quote_date is not None and r.date - r.quote_date <= timedelta(days=7) for r in carried)
    assert max(r.date for r in carried) <= last + timedelta(days=7) < min(r.date for r in gap)
    assert all(r.open is None and r.quote_date is None for r in gap)


def test_commodities_in_a_hole_of_the_rates_keep_their_rows_with_no_prices():
    # The read window (start - 14 days) is inside the USDARS hole: the rows stay, with a warning (QA ba72874).
    last, _ = _usdars_hole()
    start = last + timedelta(days=90)
    with pytest.warns(UserWarning, match="rows have no ARS rate in the 7 days up to their date"):
        rows = sync.commodities("GC", start, start + timedelta(days=30), "ars")
    assert rows and all(r.close is None and r.quote_date is None and r.route == "crossed" for r in rows)


@pytest.mark.parametrize("code", sorted(commodities.EARLY_DATES))
def test_commodities_early_dated_history_is_not_served(code):
    # Coverage CALENDAR_AUDIT.md C2 (operator 2026-12-21, 5b): the table keeps the old rows; commodities() drops them.
    first = commodities.EARLY_DATES[code]
    start, end = first - timedelta(days=60), first + timedelta(days=30)
    stored = sync._sync(_readers._read_prices)("commodities.prices", commodities.COMMODITIES[code][0], start, end)
    assert any(b.date < first for b in stored)
    with pytest.warns(UserWarning, match=f"^{code}: bars before {first} not served: dates 1 day early at the source"):
        rows = sync.commodities(code, start, end)
    assert rows and [r.date for r in rows] == [b.date for b in stored if b.date >= first]


def test_commodities_all_serves_every_mapped_symbol():
    assert {s for s, *_ in commodities.COMMODITIES.values()} <= {s.key for s in sync.list_series("commodities", "prices")}
    assert {r.commodity for r in sync.commodities("ALL", *_last_days(10))} == set(commodities.COMMODITIES)


def test_crypto_usd_is_the_table():
    start, end = _last_days(10)
    rows = sync.crypto("bitcoin", start, end)
    bars = sync._sync(_readers._read_prices)("crypto.prices", "BTCUSD", start, end)
    assert rows and [(r.date, r.route, r.open, r.high, r.low, r.close, r.volume_usd) for r in rows] == [
        (b.date, "stored", b.open, b.high, b.low, b.close, b.volume) for b in bars]


def test_crypto_in_eur_is_usd_times_forex_carrying_weekends():
    start, end = _last_days(20)
    usd = {r.date: r.close for r in sync.crypto("ETH", start, end) if r.close is not None}  # stored: all
    rate = {r.date: r.close for r in sync.forex("USD", "EUR", start - commodities.FX_LOOKBACK, end)}
    eur = sync.crypto("ETH", start, end, "eur")
    times = Context(prec=forex.SIG_DIGITS).multiply
    assert eur and [(r.close, r.quote_date) for r in eur] == [
        (times(usd[r.date], rate[r.quote_date]), max(d for d in rate if d <= r.date)) for r in eur]
    # FMP has Sunday forex bars (the market opens Sunday evening), so only some weekend days carry an earlier rate.
    assert any(r.quote_date < r.date for r in eur if r.date.weekday() >= 5)


def test_crypto_coins_are_the_stored_usd_symbols_and_every_name_is_stored():
    stored = {s.key for s in sync.list_series("crypto", "prices")}
    assert sync._sync(crypto._symbols)() == stored
    assert {c + "USD" for c in crypto.NAMES} <= stored
    assert {r.coin + "USD" for r in sync.crypto("ALL", *_last_days(10))} == stored


def test_index_is_the_table():
    start, end = _last_days(10)
    rows = sync.index("s&p 500", start, end)
    bars = sync._sync(_readers._read_prices)("equity_indexes.prices", "^GSPC", start, end)
    assert rows and [(r.index, r.date, r.open, r.high, r.low, r.close, r.volume) for r in rows] == [
        ("^GSPC", b.date, b.open, b.high, b.low, b.close, b.volume) for b in bars]
    assert sync.index("spx", start, end) == rows


def test_index_names_cover_exactly_the_stored_indexes():
    stored = {s.key for s in sync.list_series("equity_indexes", "prices")}
    assert sync._sync(index._symbols)() == stored == set(index.INDEXES)
    assert {r.index for r in sync.index("ALL", *_last_days(10))} == stored


def test_index_in_another_currency_is_the_level_times_forex():
    start, end = _last_days(20)
    level = {r.date: r.close for r in sync.index("^N225", start, end) if r.close is not None}  # stored: all
    rate = {r.date: r.close for r in sync.forex("JPY", "EUR", start - commodities.FX_LOOKBACK, end)}
    eur = sync.index("nikkei 225", start, end, "eur")
    times = Context(prec=forex.SIG_DIGITS).multiply
    assert eur and [(r.date, r.close, r.quote_date) for r in eur] == [
        (d, times(level[d], rate[max(x for x in rate if x <= d)]), max(x for x in rate if x <= d)) for d in level]


def test_index_all_in_usd_leaves_out_the_volatility_series_and_keeps_usd_indexes_as_stored():
    start, end = _last_days(10)
    rows = sync.index("ALL", start, end, "USD")
    assert {r.index for r in rows} == {s for s, (_, cur) in index.INDEXES.items() if cur}
    gspc = [r for r in rows if r.index == "^GSPC"]
    assert [(r.date, r.high, r.close, r.route) for r in gspc] == [
        (r.date, r.high, r.close, "stored") for r in sync.index("^GSPC", start, end)]


def test_treasury_is_the_table():
    start, end = _last_days(10)
    stored = query("SELECT date, month3, year10, year30 FROM macro.treasury_rates WHERE date BETWEEN $1 AND $2 ORDER BY date",
                   start, end)
    assert stored and [(r.date, r.yield_pct) for r in sync.usa_treasury(start, end, "10y")] == [
        (r["date"], r["year10"]) for r in stored if r["year10"] is not None]
    rows = sync.usa_treasury(start, end)
    assert {(r.tenor, r.date): r.yield_pct for r in rows if r.tenor in ("3M", "30Y")} == {
        (t, r["date"]): r[c] for t, c in (("3M", "month3"), ("30Y", "year30")) for r in stored if r[c] is not None}


def test_treasury_tenors_are_the_table_columns_and_its_gaps_are_left_out():
    columns = {c.name for c in sync.list_columns("macro", "treasury_rates")} - {"date", "source", "ingested_at"}
    assert set(usa_treasury.TENORS.values()) == columns
    # Columbus Day 2010-10-11 is stored with no values.
    assert [r.date for r in sync.usa_treasury(date(2010, 10, 8), date(2010, 10, 12), "10Y")] == [
        date(2010, 10, 8), date(2010, 10, 12)]


@pytest.mark.filterwarnings("ignore::arora_data.usa_treasury_curve.MethodWarning")
@pytest.mark.parametrize("method", [m for m in usa_treasury_curve.METHODS if m != "nss"])
def test_treasury_curve_at_a_tenor_is_the_stored_yield(method):
    start, end = _last_days(30)
    stored = {r.date: r.yield_pct for r in sync.usa_treasury(start, end, "10Y")}
    curve = sync.usa_treasury_curve("10Y", start, end, method)
    assert stored and {p.date for p in curve} == set(stored)
    assert all(abs(p.par_yield - stored[p.date]) < Decimal("1e-8") and p.zero_rate > 0 for p in curve)


def test_treasury_curve_is_never_extrapolated_past_the_days_longest_tenor():
    # No 30Y was stored from 2002-02-19 to 2006-02-08.
    assert [p.date for p in sync.usa_treasury_curve("25Y", date(2002, 2, 15), date(2006, 2, 9))] == [
        date(2002, 2, 15), date(2006, 2, 9)]
    assert len(sync.usa_treasury_curve("20Y", date(2002, 2, 15), date(2006, 2, 9))) > 900


@pytest.mark.filterwarnings("ignore::arora_data.usa_treasury_curve.MethodWarning")
def test_treasury_curve_nss_stays_near_the_stored_yields():
    start, end = _last_days(30)
    stored = {r.date: r.yield_pct for r in sync.usa_treasury(start, end, "10Y")}
    curve = sync.usa_treasury_curve("10Y", start, end, "nss")
    assert stored and {p.date for p in curve} == set(stored)
    assert all(abs(p.par_yield - stored[p.date]) < Decimal("0.3") for p in curve)  # 27 bp is the worst since 1990


_FRED_LATEST_SQL = """
SELECT DISTINCT ON (series_id) series_id, series_name AS name, units, frequency, category
  FROM macro.observations ORDER BY series_id, date DESC
"""
_FRED_DATES_SQL = """
SELECT series_id, min(date) AS first_date, max(date) AS latest_date
  FROM macro.observations WHERE value IS NOT NULL GROUP BY series_id
"""


def test_fred_series_is_every_series_with_its_latest_labels_and_value_dates():
    dates = {r["series_id"]: (r["first_date"], r["latest_date"]) for r in query(_FRED_DATES_SQL)}
    expected = [fred.FredSeries(**dict(r), first_date=dates[r["series_id"]][0], latest_date=dates[r["series_id"]][1],
                                stale=_readers._overdue(dates[r["series_id"]][1], r["frequency"], today_et(),
                                                        r["series_id"]))
                for r in query(_FRED_LATEST_SQL)]
    stored = sync.fred_series()
    assert len(stored) > 100 and stored == expected
    assert all(_readers._resolve(s.name, stored, fred._HINT) is s for s in stored)  # every name looks its series up


def test_fred_is_the_tables_values_with_its_gaps_left_out():
    start, end = date(2025, 9, 1), date(2025, 12, 31)
    rows = query("SELECT date, value FROM macro.observations WHERE series_id = $1 AND date BETWEEN $2 AND $3 ORDER BY date",
                 "DFII10", start, end)
    assert any(r["value"] is None for r in rows)  # Thanksgiving and other bond-market holidays
    served = sync.fred("10-year tips real yield", start, end)
    assert [(v.date, v.value) for v in served] == [(r["date"], r["value"]) for r in rows if r["value"] is not None]
    assert {(v.series_id, v.units) for v in served} == {("DFII10", "Percent")}
    assert sync.fred("dfii10", start, end) == served


_DAMODARAN_EDITIONS_SQL = """
SELECT edition_date, revision, file_name, first_seen_at, mature_erp, us_erp, vol_multiplier, cds_benchmark, editor_note
  FROM macro.damodaran_crp_editions
"""


def test_damodaran_editions_is_the_table_oldest_first_with_each_editions_newest_by_first_seen_flagged():
    rows = sorted(query(_DAMODARAN_EDITIONS_SQL), key=lambda r: (r["edition_date"], r["first_seen_at"], r["revision"]))
    newest = {}
    for r in rows:  # sorted, so the last one seen per edition wins
        newest[r["edition_date"]] = r["revision"]
    expected = [damodaran_editions.CrpEdition(**dict(r), latest=newest[r["edition_date"]] == r["revision"]) for r in rows]
    stored = sync.damodaran_editions()
    assert len(stored) >= 18 and stored == expected
    assert [(e.revision, e.latest) for e in stored if e.edition_date == date(2026, 1, 1)] == [
        (1, False), (2, False), (3, False), (4, True)]
    assert all(e.first_seen_at.tzinfo is EASTERN for e in stored)
    assert stored[-1].edition_date == date(2026, 7, 1) and stored[-1].first_seen_at.date() == date(2026, 11, 12)


def test_damodaran_editions_sql_flags_the_newest_by_first_seen_not_by_revision_number():
    # Prod's revision numbers follow first_seen_at, so feed the SQL a table where they don't.
    fake = """(VALUES (date '2026-01-01', 1::smallint, 'f', timestamptz '2026-02-17', 0.04, NULL::numeric, NULL::numeric,
                       NULL::text, NULL::text),
                      (date '2026-01-01', 2::smallint, 'f', timestamptz '2026-01-07', 0.04, NULL, NULL, NULL, NULL))
               AS t(edition_date, revision, file_name, first_seen_at, mature_erp, us_erp, vol_multiplier,
                    cds_benchmark, editor_note)"""
    sql = damodaran_editions._EDITIONS_SQL.replace("macro.damodaran_crp_editions", fake)
    assert sql != damodaran_editions._EDITIONS_SQL
    assert [(r["revision"], r["latest"]) for r in query(sql)] == [(2, False), (1, True)]


_DAMODARAN_VIEW_SQL = """
SELECT edition_date, revision, entity_code, published_name, entity_type, region, moodys_rating, basis, prs_score,
       default_spread, cds_spread_net, crp, cds_crp, erp, cds_erp
  FROM macro.damodaran_country_risk_latest_revision WHERE edition_date = $1
"""


def test_damodaran_rows_are_the_latest_revision_views_edition_in_force():
    rows = sync._sync(_damodaran._rows)
    latest = max(e.edition_date for e in sync.damodaran_editions())
    expected = sorted((_damodaran._CountryRisk(**dict(r)) for r in query(_DAMODARAN_VIEW_SQL, latest)),
                      key=lambda r: r.entity_code)
    served = rows(None, None, None)
    assert len(served) >= 178 and served == expected
    assert {"AE-AZ", "AE-RK", "AE-SH", "VCT"} <= {r.entity_code for r in served}  # the four FMP never carried
    january = rows(None, date(2026, 3, 31), None)
    assert {(r.edition_date, r.revision) for r in january} == {(date(2026, 1, 1), 4)}
    assert rows("usa", date(2026, 3, 31), 1)[0].erp == Decimal("0.0447")  # January as first posted


def test_country_risk_premium_is_the_views_premiums_with_the_us_unscaled():
    latest = max(e.edition_date for e in sync.damodaran_editions())
    view = sorted(query(_DAMODARAN_VIEW_SQL, latest), key=lambda r: r["entity_code"])
    served = sync.country_risk_premium()
    assert [(r.edition_date, r.entity_code, r.published_name, r.crp, r.cds_crp) for r in served] == [
        (r["edition_date"], r["entity_code"], r["published_name"], r["crp"], r["cds_crp"]) for r in view]
    usa = {r["entity_code"]: r for r in view}["USA"]
    assert usa["crp"] == usa["default_spread"]  # the US premium is its raw default spread
    assert sync.country_risk_premium("United States")[0].crp == usa["crp"]


_DAMODARAN_ERP_SQL = """
SELECT c.edition_date, c.entity_code, c.basis, c.crp, c.erp, c.cds_crp, c.cds_erp, e.mature_erp, e.us_erp
  FROM macro.damodaran_country_risk_latest_revision c JOIN macro.damodaran_crp_editions e USING (edition_date, revision)
"""


def test_equity_risk_premium_is_the_views_premiums_and_mature_plus_crp_but_for_two_published_exceptions():
    latest = max(e.edition_date for e in sync.damodaran_editions())
    view = sorted(query(_DAMODARAN_VIEW_SQL, latest), key=lambda r: r["entity_code"])
    erp = sync.equity_risk_premium
    assert [(r.edition_date, r.entity_code, r.published_name, r.erp, r.cds_erp) for r in erp()] == [
        (r["edition_date"], r["entity_code"], r["published_name"], r["erp"], r["cds_erp"]) for r in view]
    rows = query(_DAMODARAN_ERP_SQL)
    off = {(r["edition_date"], r["entity_code"]) for r in rows if r["erp"] != r["mature_erp"] + r["crp"]}
    us = {(r["edition_date"], "USA") for r in rows if r["entity_code"] == "USA" and r["us_erp"] is not None}
    prs_2017 = {(r["edition_date"], r["entity_code"]) for r in rows
                if r["edition_date"] == date(2017, 1, 5) and r["basis"] == "prs"}
    assert len(us) >= 3 and len(prs_2017) == 24 and off == us | prs_2017  # the docstring's two exceptions, no others
    assert all(r["erp"] == r["us_erp"] for r in rows if (r["edition_date"], r["entity_code"]) in us)
    assert all(r["cds_erp"] == r["mature_erp"] + r["cds_crp"] for r in rows if r["cds_erp"] is not None)
    assert erp("Guinea", date(2017, 1, 5))[0].erp == Decimal("0.2")


_DAMODARAN_SPREAD_SQL = """
SELECT c.edition_date, c.basis, c.default_spread, c.cds_spread_net, c.cds_crp, c.cds_erp, e.cds_benchmark
  FROM macro.damodaran_country_risk_latest_revision c JOIN macro.damodaran_crp_editions e USING (edition_date, revision)
"""


def test_sovereign_spread_is_the_views_spreads_as_its_docstring_describes():
    latest = max(e.edition_date for e in sync.damodaran_editions())
    view = sorted(query(_DAMODARAN_VIEW_SQL, latest), key=lambda r: r["entity_code"])
    served = sync.sovereign_spread()
    assert [(r.edition_date, r.entity_code, r.published_name, r.default_spread, r.cds_spread_net) for r in served] == [
        (r["edition_date"], r["entity_code"], r["published_name"], r["default_spread"], r["cds_spread_net"])
        for r in view]
    rows = query(_DAMODARAN_SPREAD_SQL)
    assert all(r["default_spread"] is not None for r in rows)
    assert all(r["cds_spread_net"] >= 0 for r in rows if r["cds_spread_net"] is not None)
    assert all((r["cds_spread_net"] is None) == (r["cds_crp"] is None) == (r["cds_erp"] is None) for r in rows)
    assert all(r["cds_spread_net"] is None for r in rows if r["basis"] == "prs")
    benchmark = {r["edition_date"]: r["cds_benchmark"] for r in rows}
    assert {b for d, b in benchmark.items() if d <= date(2025, 1, 1)} == {"US"}
    assert {b for d, b in benchmark.items() if d >= date(2025, 7, 1)} == {"Switzerland"}


def test_sovereign_rating_is_the_views_ratings_with_barbados_july_2026_as_his_file_has_it():
    latest = max(e.edition_date for e in sync.damodaran_editions())
    view = sorted(query(_DAMODARAN_VIEW_SQL, latest), key=lambda r: r["entity_code"])
    rating = sync.sovereign_rating
    assert [(r.edition_date, r.entity_code, r.basis, r.moodys_rating, r.prs_score) for r in rating()] == [
        (r["edition_date"], r["entity_code"], r["basis"], r["moodys_rating"], r["prs_score"]) for r in view]
    july = date(2026, 7, 1)
    rows = sync._sync(_damodaran._rows)
    brb, blr = rows("BRB", july, None)[0], rows("BLR", july, None)[0]
    assert (brb.default_spread, brb.crp, brb.erp) == (blr.default_spread, blr.crp, blr.erp) == (
        Decimal("0.1750000000"), Decimal("0.2720367171"), Decimal("0.3140367171"))


# The Moody's terms forbid the republication of its ratings, and PRS sells its scores: no real rating or score is
# written here, and this test runs only in an internal run, where a failure can show real values.
@pytest.mark.skipif(os.environ.get("ARORA_REAL_DATA") != "1", reason="reads real Moody's ratings: ARORA_REAL_DATA=1")
def test_sovereign_rating_facts_of_the_docstrings_hold_on_the_real_ratings():
    rows = sync._sync(_damodaran._rows)
    july, april, march = date(2026, 7, 1), date(2026, 4, 1), date(2026, 3, 31)
    kenya = [rows("KEN", march, revision)[0].moodys_rating for revision in (1, 2, 3, 4)]
    assert kenya[0] == kenya[1] == kenya[2] != kenya[3]  # the Feb 16 re-issue (revision 4) changed Kenya's rating
    brb, blr = rows("BRB", july, None)[0], rows("BLR", july, None)[0]
    assert brb.moodys_rating == blr.moodys_rating  # the docstring's known source issue: typed as Belarus's
    assert brb.moodys_rating != rows("Barbados", april, None)[0].moodys_rating
    # Venezuela: Moody's withdrew its rating, and S&P's rating on Moody's scale gets that rating's spread.
    ven = rows("VEN", july, None)[0]
    same = {r.default_spread for r in rows(None, july, None) if r.moodys_rating == ven.moodys_rating and r != ven}
    assert ven.basis == "rating" and same == {ven.default_spread}


_BLS_LATEST_SQL = """
SELECT DISTINCT ON (series_id) series_id, dataset, series_name AS name, units, frequency, category
  FROM indicators.bls ORDER BY series_id, date DESC
"""
_BLS_DATES_SQL = """
SELECT series_id, min(date) AS first_date, max(date) AS latest_date
  FROM indicators.bls WHERE value IS NOT NULL GROUP BY series_id
"""


def test_bls_series_is_every_series_with_its_latest_labels_and_value_dates():
    dates = {r["series_id"]: (r["first_date"], r["latest_date"]) for r in query(_BLS_DATES_SQL)}
    expected = [usa_bls.BlsSeries(**dict(r), first_date=dates[r["series_id"]][0], latest_date=dates[r["series_id"]][1],
                                stale=_readers._overdue(dates[r["series_id"]][1], r["frequency"], today_et()))
                for r in query(_BLS_LATEST_SQL)]
    stored = sync.usa_bls_series()
    assert len(stored) >= 5 and stored == expected
    assert all(_readers._resolve(s.name, stored, usa_bls._HINT) is s for s in stored)  # every name looks its series up


def test_bls_is_the_tables_values_with_its_gaps_left_out():
    start, end = date(2025, 6, 1), date(2025, 12, 31)
    rows = query("SELECT date, value FROM indicators.bls WHERE series_id = $1 AND date BETWEEN $2 AND $3 ORDER BY date",
                 "LNS14000000", start, end)
    assert any(r["value"] is None for r in rows)  # October 2025, never published
    served = sync.usa_bls("unemployment rate (sa)", start, end)
    assert [(v.date, v.value) for v in served] == [(r["date"], r["value"]) for r in rows if r["value"] is not None]
    assert {(v.series_id, v.units) for v in served} == {("LNS14000000", "percent")}
    assert sync.usa_bls("lns14000000", start, end) == served


_BEA_LATEST_SQL = """
SELECT DISTINCT ON (series_id) series_id, dataset, series_name AS name, units, frequency, category
  FROM indicators.bea ORDER BY series_id, date DESC
"""
_BEA_DATES_SQL = """
SELECT series_id, min(date) AS first_date, max(date) AS latest_date
  FROM indicators.bea WHERE value IS NOT NULL GROUP BY series_id
"""


def test_bea_series_is_every_series_with_its_latest_labels_and_value_dates():
    dates = {r["series_id"]: (r["first_date"], r["latest_date"]) for r in query(_BEA_DATES_SQL)}
    expected = [usa_bea.BeaSeries(**dict(r), first_date=dates[r["series_id"]][0], latest_date=dates[r["series_id"]][1],
                                stale=_readers._overdue(dates[r["series_id"]][1], r["frequency"], today_et()))
                for r in query(_BEA_LATEST_SQL)]
    stored = sync.usa_bea_series()
    assert len(stored) >= 21 and stored == expected
    assert len({s.dataset for s in stored}) >= 6
    assert all(_readers._resolve(s.name, stored, usa_bea._HINT) is s for s in stored)  # every name looks its series up


def test_bea_is_the_tables_values_in_their_own_dataset():
    start, end = date(2024, 1, 1), date(2025, 12, 31)
    rows = query("SELECT date, value FROM indicators.bea WHERE dataset = $1 AND series_id = $2 AND date BETWEEN $3 AND $4"
                 " ORDER BY date", "bea/nipa_t10101", "A191RL", start, end)
    served = sync.usa_bea("real gdp, percent change (annual rate)", start, end)
    assert len(rows) == 8 and [(v.date, v.value) for v in served] == [(r["date"], r["value"]) for r in rows]
    assert {(v.series_id, v.units) for v in served} == {("A191RL", "percent change, annual rate")}
    assert sync.usa_bea("a191rl", start, end) == served


_NYFED_LATEST_SQL = """
SELECT DISTINCT ON (series_id) series_id, dataset, series_name AS name, units, frequency, category
  FROM indicators.nyfed ORDER BY series_id, date DESC
"""
_NYFED_DATES_SQL = """
SELECT series_id, min(date) AS first_date, max(date) AS latest_date
  FROM indicators.nyfed WHERE value IS NOT NULL GROUP BY series_id
"""


def test_nyfed_series_is_every_series_with_its_latest_labels_and_value_dates():
    dates = {r["series_id"]: (r["first_date"], r["latest_date"]) for r in query(_NYFED_DATES_SQL)}
    expected = [usa_nyfed.NyfedSeries(**dict(r), first_date=dates[r["series_id"]][0], latest_date=dates[r["series_id"]][1],
                                  stale=_readers._overdue(dates[r["series_id"]][1], r["frequency"], today_et()))
                for r in query(_NYFED_LATEST_SQL)]
    stored = sync.usa_nyfed_series()
    assert len(stored) >= 13 and stored == expected
    assert {s.dataset for s in stored} == {"nyfed/reference_rates", "nyfed/soma_summary"}
    assert all(_readers._resolve(s.name, stored, usa_nyfed._HINT) is s for s in stored)  # every name looks its series up


def test_nyfed_is_the_tables_values_with_its_gaps_left_out():
    start, end = date(2014, 4, 1), date(2014, 6, 30)
    rows = query("SELECT date, value FROM indicators.nyfed WHERE dataset = $1 AND series_id = $2 AND date BETWEEN $3 AND $4"
                 " ORDER BY date", "nyfed/soma_summary", "frn", start, end)
    assert any(r["value"] is None for r in rows)  # no floating-rate notes held before 2014-05-21
    served = sync.usa_nyfed("soma floating-rate notes", start, end)
    assert [(v.date, v.value) for v in served] == [(r["date"], r["value"]) for r in rows if r["value"] is not None]
    assert served[0].date == date(2014, 5, 21)
    assert {(v.series_id, v.units) for v in served} == {("frn", "USD millions")}
    assert sync.usa_nyfed("FRN", start, end) == served


def test_nyfed_sofr_skips_good_friday_and_effr_does_not():
    day = date(2026, 4, 3)
    assert [v.date for v in sync.usa_nyfed("sofr", day, day)] == []
    assert [(v.date, v.units) for v in sync.usa_nyfed("effr", day, day)] == [(day, "percent")]


_TREASURY_FISCAL_LATEST_SQL = """
SELECT DISTINCT ON (series_id) series_id, dataset, series_name AS name, units, frequency, category
  FROM indicators.treasury_fiscal ORDER BY series_id, date DESC
"""
_TREASURY_FISCAL_DATES_SQL = """
SELECT series_id, min(date) AS first_date, max(date) AS latest_date
  FROM indicators.treasury_fiscal WHERE value IS NOT NULL GROUP BY series_id
"""


def test_treasury_fiscal_series_is_every_series_with_its_latest_labels_and_value_dates():
    dates = {r["series_id"]: (r["first_date"], r["latest_date"]) for r in query(_TREASURY_FISCAL_DATES_SQL)}
    expected = [usa_treasury_fiscal.TreasuryFiscalSeries(**dict(r), first_date=dates[r["series_id"]][0],
                                                     latest_date=dates[r["series_id"]][1],
                                                     stale=_readers._overdue(dates[r["series_id"]][1], r["frequency"],
                                                                           today_et()))
                for r in query(_TREASURY_FISCAL_LATEST_SQL)]
    stored = sync.usa_treasury_fiscal_series()
    assert len(stored) >= 3 and stored == expected
    assert {s.series_id: s.first_date for s in stored if s.series_id != "intragov_hold_amt"} == {
        "tot_pub_debt_out_amt": date(1993, 4, 1), "debt_held_public_amt": date(1997, 9, 30)}
    assert all(_readers._resolve(s.name, stored, usa_treasury_fiscal._HINT) is s for s in stored)


def test_treasury_fiscal_is_the_tables_values_with_its_gaps_left_out():
    start, end = date(2005, 3, 1), date(2005, 4, 30)
    rows = query("SELECT date, value FROM indicators.treasury_fiscal WHERE series_id = $1 AND date BETWEEN $2 AND $3"
                 " ORDER BY date", "debt_held_public_amt", start, end)
    assert any(r["value"] is None for r in rows)  # split out of the total only at month end before 2005-04-04
    served = sync.usa_treasury_fiscal("debt held by the public", start, end)
    assert [(v.date, v.value) for v in served] == [(r["date"], r["value"]) for r in rows if r["value"] is not None]
    assert [v.date for v in served][:2] == [date(2005, 3, 31), date(2005, 4, 4)]
    assert {(v.series_id, v.units) for v in served} == {("debt_held_public_amt", "USD millions")}
    assert sync.usa_treasury_fiscal("DEBT_HELD_PUBLIC_AMT", start, end) == served


def test_treasury_fiscal_parts_add_up_to_the_total():
    # Treasury restated 2025-08-04 (its total was 10,000 USD millions below the parts until then; seen 2026-12-11).
    # No tolerance: the values are exact, and only 2011-02-01 is off, by Treasury's own 3 cents.
    both = """
          FROM indicators.treasury_fiscal t
          JOIN indicators.treasury_fiscal p ON p.date = t.date AND p.series_id = 'debt_held_public_amt'
          JOIN indicators.treasury_fiscal i ON i.date = t.date AND i.series_id = 'intragov_hold_amt'
         WHERE t.series_id = 'tot_pub_debt_out_amt' AND p.value IS NOT NULL AND i.value IS NOT NULL"""
    assert query(f"SELECT count(*) AS days {both}")[0]["days"] > 5000  # every day from 2005-04-04: not empty
    rows = query(f"SELECT t.date, p.value + i.value - t.value AS gap {both} AND p.value + i.value <> t.value"
                 " ORDER BY t.date")
    assert [(r["date"], r["gap"]) for r in rows] == [(date(2011, 2, 1), Decimal("0.00000003"))]


_OFR_LATEST_SQL = """
SELECT DISTINCT ON (series_id) series_id, dataset, series_name AS name, units, frequency, category
  FROM indicators.ofr WHERE dataset <> 'ofr/hedge_fund_monitor' ORDER BY series_id, date DESC
"""
_OFR_DATES_SQL = """
SELECT series_id, min(date) AS first_date, max(date) AS latest_date
  FROM indicators.ofr WHERE value IS NOT NULL AND dataset <> 'ofr/hedge_fund_monitor' GROUP BY series_id
"""


def test_ofr_series_is_every_series_with_its_latest_labels_and_value_dates():
    dates = {r["series_id"]: (r["first_date"], r["latest_date"]) for r in query(_OFR_DATES_SQL)}
    # A series with no value on any day has no dates (7 on 2026-11-25, for example NYPD-PD_SB_TOT-A).
    expected = []
    for r in query(_OFR_LATEST_SQL):
        first, latest = dates.get(r["series_id"], (None, None))
        expected.append(usa_ofr.OfrSeries(**dict(r), first_date=first, latest_date=latest,
                                      ended=latest is not None and today_et() - latest > timedelta(days=120),
                                      stale=_readers._overdue(latest, r["frequency"], today_et(), r["series_id"])))
    stored = sync.usa_ofr_series()
    assert len(stored) >= 5 and stored == expected
    # DVP's first stored day, 2018-05-07, has no value.
    assert {s.series_id: s.first_date for s in stored}["REPO-DVP_AR_OO-P"] == date(2018, 5, 8)
    assert all(_readers._resolve(s.name, stored, usa_ofr._HINT) is s for s in stored)
    # The table holds the Hedge Fund Monitor, but usa_ofr_series() does not give it until a person checks its terms.
    assert {s.dataset for s in stored} <= {"ofr/short_term_funding", "ofr/financial_stress_index"}


def test_ofr_series_counts_are_the_full_ofr_set_without_the_hedge_fund_monitor():
    # OFR-FULL stores 948 series. usa_ofr_series() gives 451 of them: not the 497 of the Hedge Fund Monitor.
    counts = Counter((s.dataset, s.category) for s in sync.usa_ofr_series())
    assert counts == {("ofr/short_term_funding", "repo"): 164, ("ofr/short_term_funding", "mmf"): 42,
                      ("ofr/short_term_funding", "nypd"): 194, ("ofr/short_term_funding", "fnyr"): 30,
                      ("ofr/short_term_funding", "tyld"): 12, ("ofr/financial_stress_index", "fsi"): 9}
    stored = query("SELECT count(DISTINCT series_id) AS n FROM indicators.ofr WHERE dataset = 'ofr/hedge_fund_monitor'")
    assert stored[0]["n"] == 497


def test_ofr_is_the_tables_values_with_its_gaps_left_out():
    start, end = date(2025, 1, 1), date(2025, 2, 28)
    rows = query("SELECT date, value FROM indicators.ofr WHERE series_id = $1 AND date BETWEEN $2 AND $3"
                 " ORDER BY date", "REPO-DVP_AR_OO-P", start, end)
    assert any(r["value"] is None for r in rows)  # days that failed OFR's disclosure threshold
    # Use the name that the table has now. OFR-FULL changes it to the OFR name.
    name = {s.series_id: s.name for s in sync.usa_ofr_series()}["REPO-DVP_AR_OO-P"]
    assert name
    served = sync.usa_ofr(name.upper(), start, end)
    assert [(v.date, v.value) for v in served] == [(r["date"], r["value"]) for r in rows if r["value"] is not None]
    assert {(v.series_id, v.units) for v in served} == {("REPO-DVP_AR_OO-P", "percent")}
    assert sync.usa_ofr("repo-dvp_ar_oo-p", start, end) == served


def test_ofr_gives_no_rows_for_an_ended_series_and_the_rows_of_a_fresh_one():
    stored = sync.usa_ofr_series()
    old = next(s for s in stored if s.ended)
    assert old.latest_date and today_et() - old.latest_date > timedelta(days=120)
    # The table keeps the rows of the ended series, but usa_ofr() does not give them.
    assert query("SELECT count(*) AS n FROM indicators.ofr WHERE provider = 'ofr' AND dataset = $1 AND series_id = $2"
                 " AND value IS NOT NULL", old.dataset, old.series_id)[0]["n"] > 0
    assert warned(sync.usa_ofr, old.series_id, date(1990, 1, 1)) == (
        [], [f"{old.series_id}: ended: last value {old.latest_date}; not served"])
    fresh = next(s for s in stored if s.series_id == "OFR_FSI")
    assert not fresh.ended
    rows, caught = warned(sync.usa_ofr, "OFR_FSI", fresh.latest_date)
    assert caught == [] and [v.date for v in rows] == [fresh.latest_date]


def test_ofr_hides_a_stale_series_that_is_not_ended():
    # Shared stale rule (Control 2026-12-21). On 2026-12-21: 7 sparse series, for example NYPD-PD_SB_AG_TOT-A.
    stored = sync.usa_ofr_series()
    assert all(s.stale for s in stored if s.ended)  # 120 days is after every deadline of these frequencies
    hidden = [s for s in stored if s.stale and not s.ended]
    for s in hidden[:2]:
        assert warned(sync.usa_ofr, s.series_id, date(1990, 1, 1)) == (
            [], [f"{s.series_id}: stale: last value {s.latest_date}; not served"])
    served = [s for s in stored if s.stale is False]
    assert len(served) >= 200 and {s.category for s in served} >= {"repo", "fnyr", "tyld", "fsi", "nypd", "mmf"}


def test_ofr_dvp_gaps_and_negative_days_are_the_ones_the_docstring_names():
    rows = query("""
        SELECT count(*) FILTER (WHERE value IS NULL) AS nulls, min(date) FILTER (WHERE value IS NULL) AS first_null,
               max(date) FILTER (WHERE value IS NULL) AS last_null, count(*) FILTER (WHERE value < 0) AS negative,
               min(date) FILTER (WHERE value < 0) AS first_negative, max(date) FILTER (WHERE value < 0) AS last_negative
          FROM indicators.ofr WHERE series_id = 'REPO-DVP_AR_OO-P'""")
    assert dict(rows[0]) == {"nulls": 96, "first_null": date(2018, 5, 7), "last_null": date(2025, 2, 6),
                             "negative": 94, "first_negative": date(2020, 3, 24), "last_negative": date(2022, 3, 14)}
    month_ends = query("SELECT count(*) AS n FROM indicators.ofr WHERE series_id = 'MMF-MMF_TOT-M'"
                       " AND date <> (date_trunc('month', date) + interval '1 month - 1 day')::date")
    assert month_ends[0]["n"] == 0


_EIA_LATEST_SQL = """
SELECT DISTINCT ON (series_id) series_id, dataset, series_name AS name, units, frequency, category
  FROM indicators.eia ORDER BY series_id, date DESC
"""
_EIA_DATES_SQL = """
SELECT series_id, min(date) AS first_date, max(date) AS latest_date
  FROM indicators.eia WHERE value IS NOT NULL GROUP BY series_id
"""


def test_eia_series_is_every_series_with_its_latest_labels_and_value_dates():
    dates = {r["series_id"]: (r["first_date"], r["latest_date"]) for r in query(_EIA_DATES_SQL)}
    expected = [usa_eia.EiaSeries(**dict(r), first_date=dates.get(r["series_id"], (None, None))[0],
                              latest_date=dates.get(r["series_id"], (None, None))[1],
                              stale=_readers._overdue(dates.get(r["series_id"], (None, None))[1], r["frequency"],
                                                    today_et()))
                for r in query(_EIA_LATEST_SQL)]
    stored = sync.usa_eia_series()
    assert stored == expected
    assert {"RWTC", "RBRTE", "EER_EPMRU_PF4_RGC_DPG", "EER_EPD2F_PF4_Y35NY_DPG", "EER_EPLLPA_PF4_Y44MB_DPG",
            "RNGWHHD", "MCRFPUS2"} <= {s.series_id for s in stored}
    assert all(s.name and _readers._resolve(s.name, stored, usa_eia._HINT) is s for s in stored)


def test_eia_series_filters_give_the_series_the_table_holds_for_each_dataset_and_frequency():
    # The table can get new series (EIA-ADD added the weekly ones), thus the counts come from the table at run time.
    rows = query("SELECT dataset, frequency, count(DISTINCT series_id) AS n FROM indicators.eia GROUP BY 1, 2")
    assert Counter((s.dataset, s.frequency) for s in sync.usa_eia_series()) == {
        (r["dataset"], r["frequency"]): r["n"] for r in rows}
    for r in rows:
        picked = sync.usa_eia_series(dataset=r["dataset"], frequency=r["frequency"])
        assert len(picked) == r["n"] and {(s.dataset, s.frequency) for s in picked} == {(r["dataset"], r["frequency"])}
    for f in {r["frequency"] for r in rows}:
        assert len(sync.usa_eia_series(frequency=f)) == sum(r["n"] for r in rows if r["frequency"] == f)
    with pytest.raises(ValueError, match="is not a stored EIA frequency"):
        sync.usa_eia_series(frequency="daily")


def test_eia_is_the_tables_values():
    start, end = date(2020, 1, 1), date(2020, 12, 31)
    rows = query("SELECT date, value FROM indicators.eia WHERE series_id = 'RWTC' AND date BETWEEN $1 AND $2"
                 " ORDER BY date", start, end)
    served = sync.usa_eia("WTI CRUDE SPOT (CUSHING)", start, end)
    assert len(rows) == 12
    assert [(v.date, v.value) for v in served] == [(r["date"], r["value"]) for r in rows if r["value"] is not None]
    assert {(v.series_id, v.units) for v in served} == {("RWTC", "$/BBL")}
    assert sync.usa_eia("rwtc", start, end) == served


_USDA_LATEST_SQL = """
SELECT DISTINCT ON (series_id) series_id, dataset, series_name AS name, units, frequency, category
  FROM indicators.usda ORDER BY series_id, date DESC
"""
_USDA_DATES_SQL = """
SELECT series_id, min(date) AS first_date, max(date) AS latest_date
  FROM indicators.usda WHERE value IS NOT NULL GROUP BY series_id
"""


def test_usda_series_is_every_series_with_its_latest_labels_and_value_dates():
    dates = {r["series_id"]: (r["first_date"], r["latest_date"]) for r in query(_USDA_DATES_SQL)}
    expected = [usa_usda.UsdaSeries(**dict(r), first_date=dates.get(r["series_id"], (None, None))[0],
                                latest_date=dates.get(r["series_id"], (None, None))[1],
                                stale=_readers._overdue(dates.get(r["series_id"], (None, None))[1], r["frequency"],
                                                      today_et()))
                for r in query(_USDA_LATEST_SQL)]
    stored = sync.usa_usda_series()
    assert stored == expected
    assert len(stored) >= 19 and {s.dataset for s in stored} >= {
        "usda/corn", "usda/soybeans", "usda/wheat", "usda/cotton", "usda/cattle", "usda/hogs", "usda/milk"}
    assert all(s.name and _readers._resolve(s.name, stored, usa_usda._HINT) is s for s in stored)


@pytest.mark.parametrize(("sql", "provider"), [(usa_eia._SERIES_SQL, "eia"), (usa_usda._SERIES_SQL, "usda")])
def test_the_eia_and_usda_lists_use_the_index_in_each_of_their_5_reads(sql, provider):
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}"))
    assert "Seq Scan" not in plan and plan.count(f"(provider = '{provider}'") == 5, plan


def test_usda_does_not_serve_the_stale_wheat_yield_sep_forecast():
    # NASS gave the wheat yield SEP forecast only for 1990 to 1999: the one stale USDA series on 2026-12-20.
    old = "WHEAT - YIELD, MEASURED IN BU / ACRE | SEP FORECAST"
    assert [s.stale for s in sync.usa_usda_series() if s.series_id == old] == [True]
    with warnings.catch_warnings(record=True) as caught:
        assert sync.usa_usda(old, date(1990, 1, 1)) == []
    assert [str(w.message) for w in caught] == [f"{old}: stale: last value 1999-01-01; not served"]


def test_usda_series_filters_give_the_series_the_table_holds_for_each_dataset_and_frequency():
    # USDA-ADD can add series and frequencies, thus the counts come from the table at run time.
    rows = query("SELECT dataset, frequency, count(DISTINCT series_id) AS n FROM indicators.usda GROUP BY 1, 2")
    assert Counter((s.dataset, s.frequency) for s in sync.usa_usda_series()) == {
        (r["dataset"], r["frequency"]): r["n"] for r in rows}
    for r in rows:
        picked = sync.usa_usda_series(dataset=r["dataset"], frequency=r["frequency"])
        assert len(picked) == r["n"] and {(s.dataset, s.frequency) for s in picked} == {(r["dataset"], r["frequency"])}
    with pytest.raises(ValueError, match="is not a stored USDA frequency"):
        sync.usa_usda_series(frequency="daily")


def test_usda_is_the_tables_values():
    start, end = date(2016, 1, 1), date(2025, 12, 31)
    rows = query("SELECT date, value FROM indicators.usda WHERE series_id = 'CORN, GRAIN - PRICE RECEIVED, MEASURED IN $ / BU'"
                 " AND date BETWEEN $1 AND $2 ORDER BY date", start, end)
    served = sync.usa_usda("CORN PRICE RECEIVED", start, end)
    assert len(rows) == 10
    assert [(v.date, v.value) for v in served] == [(r["date"], r["value"]) for r in rows if r["value"] is not None]
    assert {(v.series_id, v.units) for v in served} == {("CORN, GRAIN - PRICE RECEIVED, MEASURED IN $ / BU", "$/BU")}
    assert sync.usa_usda(" corn, grain - price received, measured in $ / bu", start, end) == served


def test_usda_dates_forms_and_first_years_are_the_ones_the_docstring_names():
    # The docstring names these facts. A USDA-ADD load that changes them must also change the docstring.
    dates = query("SELECT count(*) FILTER (WHERE frequency = 'annual' AND date <> date_trunc('year', date)::date)"
                  " AS not_jan1, count(*) FILTER (WHERE frequency <> 'annual'"
                  " AND date <> date_trunc('month', date)::date) AS not_month_start,"
                  " count(*) FILTER (WHERE frequency IS NULL) AS no_frequency FROM indicators.usda")
    assert dict(dates[0]) == {"not_jan1": 0, "not_month_start": 0, "no_frequency": 0}
    stored = sync.usa_usda_series()
    # 2026-12-09: 7 commodity, 7 price, 3 stocks, 7 inventory, 6 other monthly and 8 forecast datasets
    assert len(stored) == 95 and len({s.dataset for s in stored}) == 38
    suffix = {"monthly": " | MONTHLY", "point_in_time": " | POINT IN TIME"}
    assert {s.frequency for s in stored} == {"annual", *suffix}
    assert all(s.series_id.endswith(suffix[s.frequency or ""]) for s in stored if s.frequency != "annual")
    commodities = {"usda/corn", "usda/soybeans", "usda/wheat", "usda/cotton", "usda/cattle", "usda/hogs", "usda/milk"}
    assert all(s.frequency == "annual" and " | " not in s.series_id for s in stored if s.dataset in commodities)
    forecasts = [s for s in stored if s.dataset.endswith("_forecast")]
    assert len(forecasts) == 33 and all(s.frequency == "annual" for s in forecasts)
    assert all(re.search(r" \| (JUL|AUG|SEP|OCT|NOV|DEC|JAN) FORECAST$", s.series_id) for s in forecasts)
    months = {}
    for s in forecasts:
        months.setdefault(s.dataset.removeprefix("usda/").removesuffix("_forecast"), set()).add(s.series_id[-12:-9])
    corn = {"AUG", "SEP", "OCT", "NOV"}
    assert months == {"corn_production": corn, "corn_yield": corn, "soybeans_production": corn, "soybeans_yield": corn,
                      "wheat_production": {"JUL", "AUG"}, "wheat_yield": {"JUL", "AUG", "SEP"},
                      "cotton_production": corn | {"DEC", "JAN"}, "cotton_yield": corn | {"DEC", "JAN"}}
    assert [s.latest_date for s in forecasts if s.series_id.startswith("WHEAT - YIELD") and "SEP" in s.series_id] == [
        date(1999, 1, 1)]
    marketing = [s for s in stored if s.series_id.endswith(" | MARKETING YEAR")]
    assert len(marketing) == 7
    assert {(s.frequency, s.dataset.endswith("_price")) for s in marketing} == {("annual", True)}
    first = {s.series_id: s.first_date for s in sync.usa_usda_series(frequency="annual")}
    prices = {i: d for i, d in first.items() if "PRICE RECEIVED" in i and " | " not in i}  # the calendar-year form
    assert len(prices) == 8
    assert prices.pop("HOGS - PRICE RECEIVED, MEASURED IN $ / CWT") == date(1988, 1, 1)
    assert set(prices.values()) == {date(1996, 1, 1)}
    assert [(v.date.year, v.units) for v in sync.usa_usda("HOGS - INVENTORY", date(1866, 1, 1))] == [
        (2024, "HEAD"), (2025, "HEAD")]


_DBNOMICS_LATEST_SQL = """
SELECT * FROM (SELECT DISTINCT ON (dataset, series_id) series_id, dataset, series_name AS name, units, frequency, category
                 FROM indicators.dbnomics ORDER BY dataset, series_id, date DESC) l
 ORDER BY series_id, dataset
"""
_DBNOMICS_DATES_SQL = """
SELECT dataset, series_id, min(date) AS first_date, max(date) AS latest_date
  FROM indicators.dbnomics WHERE value IS NOT NULL GROUP BY dataset, series_id
"""


def test_dbnomics_series_is_every_series_with_its_latest_labels_value_dates_country_and_stale_flag():
    dates = {(r["dataset"], r["series_id"]): (r["first_date"], r["latest_date"]) for r in query(_DBNOMICS_DATES_SQL)}
    expected = []
    for r in query(_DBNOMICS_LATEST_SQL):
        first, latest = dates.get((r["dataset"], r["series_id"]), (None, None))
        expected.append(dbnomics.DbnomicsSeries(
            **dict(r), first_date=first, latest_date=latest, country=dbnomics._country(r["dataset"], r["series_id"]),
            stale=_readers._overdue(latest, r["frequency"], today_et(), r["series_id"])))
    stored = sync.dbnomics_series()
    assert stored == expected
    # Each dataset has a country rule, thus a new dataset fails here until _AREA names it.
    assert all(s.country for s in stored)
    assert all(s.name and _readers._resolve(s.name, stored, dbnomics._HINT) is s for s in stored)


def test_dbnomics_series_filters_give_the_series_the_table_holds_for_each_dataset_and_frequency():
    rows = query("SELECT dataset, frequency, count(DISTINCT series_id) AS n FROM indicators.dbnomics GROUP BY 1, 2")
    assert Counter((s.dataset, s.frequency) for s in sync.dbnomics_series()) == {
        (r["dataset"], r["frequency"]): r["n"] for r in rows}
    for r in rows:
        picked = sync.dbnomics_series(dataset=r["dataset"], frequency=r["frequency"])
        assert len(picked) == r["n"] and {(s.dataset, s.frequency) for s in picked} == {(r["dataset"], r["frequency"])}
    with pytest.raises(ValueError, match="is not a stored DBnomics frequency"):
        sync.dbnomics_series(frequency="hourly")


def test_dbnomics_is_the_tables_values_without_the_na_rows():
    start, end = date(1991, 1, 1), date(2000, 12, 31)
    rows = query("SELECT date, value FROM indicators.dbnomics WHERE dataset = 'ECB/HICP'"
                 " AND series_id = 'M.U2.N.000000.4D0.ANR' AND date BETWEEN $1 AND $2 ORDER BY date", start, end)
    served = sync.dbnomics("m.u2.n.000000.4d0.anr", start, end)
    assert any(r["value"] is None for r in rows) and any(r["value"] is not None for r in rows)
    assert [(v.date, v.value) for v in served] == [(r["date"], r["value"]) for r in rows if r["value"] is not None]
    assert {(v.series_id, v.units) for v in served} == {("M.U2.N.000000.4D0.ANR", "percent")}


def test_dbnomics_gives_no_rows_for_a_stale_series_also_for_an_old_range_and_the_rows_of_a_fresh_one():
    stored = sync.dbnomics_series()
    ids = Counter(s.series_id for s in stored)
    stale = next(s for s in stored if s.stale is True and ids[s.series_id] == 1)
    assert stale.first_date  # the table keeps its rows
    assert warned(sync.dbnomics, stale.series_id, stale.first_date, stale.first_date) == (
        [], [f"{stale.series_id}: stale: last value {stale.latest_date}; not served"])
    fresh = next(s for s in stored if s.stale is False and ids[s.series_id] == 1)
    rows, caught = warned(sync.dbnomics, fresh.series_id, fresh.first_date, fresh.first_date)
    assert caught == [] and [v.date for v in rows] == [fresh.first_date]
    assert "stale" not in rows[0].model_dump()


_CENSUS_TABLES = ("indicators.census_asm", "indicators.census_bds", "indicators.census_govs", "indicators.census_intltrade")
_CENSUS_ROWS = """
WITH t AS (SELECT 'indicators.census_asm' AS tbl, * FROM indicators.census_asm
           UNION ALL SELECT 'indicators.census_bds', * FROM indicators.census_bds
           UNION ALL SELECT 'indicators.census_govs', * FROM indicators.census_govs
           UNION ALL SELECT 'indicators.census_intltrade', * FROM indicators.census_intltrade)
SELECT l.*, d.first_date, d.latest_date
  FROM (SELECT DISTINCT ON (dataset, series_id) tbl AS "table", series_id, dataset, series_name AS name, units,
               frequency, category FROM t ORDER BY dataset, series_id, date DESC) l
  LEFT JOIN (SELECT dataset, series_id, min(date) AS first_date, max(date) AS latest_date FROM t
              WHERE value IS NOT NULL GROUP BY dataset, series_id) d USING (dataset, series_id)
"""


def test_census_series_is_every_series_of_the_4_tables_with_its_labels_value_dates_and_flags():
    expected = [usa_census.CensusSeries(**dict(r), ended=r["dataset"] == "census/asm",
                                    stale=None if r["dataset"] == "census/asm" else
                                    _readers._stale(r["latest_date"], r["frequency"], today_et(),
                                                    850 if r["dataset"] == "census/bds" else 120))
                for r in query(_CENSUS_ROWS)]
    stored = sync.usa_census_series()
    assert sorted(stored, key=lambda s: (s.dataset, s.series_id)) == sorted(expected, key=lambda s: (s.dataset, s.series_id))
    assert [(s.dataset, s.series_id) for s in stored] == sorted((s.dataset, s.series_id) for s in stored)
    assert {s.table for s in stored} == set(_CENSUS_TABLES)


def test_census_series_filters_give_the_series_the_tables_hold_for_each_dataset_and_frequency():
    stored = sync.usa_census_series()
    for dataset in {s.dataset for s in stored}:
        assert sync.usa_census_series(dataset=dataset) == [s for s in stored if s.dataset == dataset]
    for frequency in {s.frequency for s in stored}:
        assert sync.usa_census_series(frequency=frequency) == [s for s in stored if s.frequency == frequency]
    with pytest.raises(ValueError, match="is not a stored Census frequency"):
        sync.usa_census_series(frequency="weekly")


def test_census_is_the_tables_values_and_a_shared_id_needs_the_dataset():
    start, end = date(2015, 1, 1), date(2022, 12, 31)
    rows = query("SELECT date, value FROM indicators.census_bds WHERE dataset = 'census/bds' AND series_id = 'EMP'"
                 " AND date BETWEEN $1 AND $2 ORDER BY date", start, end)
    served = sync.usa_census("emp", start, end, dataset="census/bds")
    assert len(rows) == 8
    assert [(v.date, v.value) for v in served] == [(r["date"], r["value"]) for r in rows if r["value"] is not None]
    with pytest.raises(ValueError, match="^'EMP' is a series of 2 datasets: give dataset=, one of census/asm, census/bds$"):
        sync.usa_census("EMP", start, end)
    trade = query("SELECT date, value FROM indicators.census_intltrade WHERE dataset = 'census/intltrade_imports_enduse'"
                  " AND series_id = '4' AND date BETWEEN $1 AND $2 ORDER BY date", date(2025, 1, 1), date(2025, 12, 31))
    assert len(trade) == 12
    assert [(v.date, v.value) for v in sync.usa_census("Imports: consumer goods", date(2025, 1, 1), date(2025, 12, 31))] == [
        (r["date"], r["value"]) for r in trade]


def test_census_gives_no_rows_for_an_ended_or_a_stale_series():
    stored = sync.usa_census_series()
    ended = next(s for s in stored if s.ended)
    assert ended.dataset == "census/asm" and ended.stale is None
    assert warned(sync.usa_census, ended.series_id, date(1990, 1, 1), dataset=ended.dataset) == (
        [], [f"{ended.series_id}: ended: last value {ended.latest_date}; not served"])
    # On 2026-12-20 no Census series is stale. The offline tests cover the stale case.
    for s in [s for s in stored if s.stale][:1]:
        assert warned(sync.usa_census, s.series_id, date(1990, 1, 1), dataset=s.dataset) == (
            [], [f"{s.series_id}: stale: last value {s.latest_date}; not served"])


# ICI: these tests compare the functions with the table, and keep no ICI value in the repo.
_ICI_ROWS = """
SELECT DISTINCT ON (dataset, series_id) series_id, dataset, series_name AS name, units, frequency, category,
       min(date) FILTER (WHERE value IS NOT NULL) OVER (PARTITION BY dataset, series_id) AS first_date,
       max(date) FILTER (WHERE value IS NOT NULL) OVER (PARTITION BY dataset, series_id) AS latest_date
  FROM indicators.ici WHERE provider = 'ici'
 ORDER BY dataset, series_id, date DESC
"""


def test_ici_series_is_every_series_of_the_table_with_its_labels_value_dates_id_parts_and_stale_flag():
    expected = [usa_ici.IciSeries(**dict(r), block=r["series_id"].split(".")[0], fund_category=r["series_id"].split(".")[1],
                              stale=_readers._overdue(r["latest_date"], r["frequency"], today_et()))
                for r in query(_ICI_ROWS)]
    stored = sync.usa_ici_series()
    assert stored == expected
    assert {s.block for s in stored} == {"all", "institutional", "retail"}
    assert sync.usa_ici_series(frequency="weekly") == [s for s in stored if s.frequency == "weekly"]
    with pytest.raises(ValueError, match="is not a stored ICI dataset"):
        sync.usa_ici_series(dataset="mmf_flows")


def test_ici_is_the_tables_values_by_id_or_name_and_no_rows_when_stale(monkeypatch):
    # The main repo loads ICI by hand, thus the test sets today to the latest week: the series is fresh then.
    latest = next(s.latest_date for s in sync.usa_ici_series() if s.series_id == "retail.total")
    assert latest is not None
    monkeypatch.setattr(usa_ici, "today_et", lambda: latest)
    start, end = latest - timedelta(days=365), latest
    rows = query("SELECT date, value FROM indicators.ici WHERE provider = 'ici' AND dataset = 'mmf_assets'"
                 " AND series_id = 'retail.total' AND date BETWEEN $1 AND $2 ORDER BY date", start, end)
    assert rows, "indicators.ici has no retail.total value in the last year"
    served, caught = warned(sync.usa_ici, "retail.total", start, end)
    assert caught == []
    assert [(v.date, v.value, v.units) for v in served] == [(r["date"], r["value"], "USD millions") for r in rows
                                                            if r["value"] is not None]
    assert sync.usa_ici("MMF total net assets — Retail — Total", start, end) == served
    # 53 days after the latest week (7 to the next week, + 45, + 1), the series is stale: no rows; the table keeps them.
    monkeypatch.setattr(usa_ici, "today_et", lambda: latest + timedelta(days=53))
    assert warned(sync.usa_ici, "retail.total", start, end) == (
        [], [f"retail.total: stale: last value {latest}; not served"])


# CFTC: the trader groups that the main repo's parser writes for each report.
# Each dataset: a contract with a report in the last 60 days, and the trader groups.
_LEGACY = {"commercial", "noncommercial", "nonreportable", "total"}
_DISAGGREGATED = {"producer_merchant", "swap_dealer", "managed_money", "other_reportable", "total_reportable",
                  "nonreportable", "total"}
_TFF = {"dealer", "asset_manager", "leveraged_funds", "other_reportable", "total_reportable", "nonreportable", "total"}
_COT_GROUPS = {"cot_legacy_futures": ("001602", _LEGACY), "cot_legacy_combined": ("001602", _LEGACY),
               "cot_disaggregated_futures": ("001602", _DISAGGREGATED),
               "cot_disaggregated_combined": ("001602", _DISAGGREGATED),
               "cot_tff_futures": ("13874A", _TFF), "cot_tff_combined": ("13874A", _TFF)}


def test_cftc_cot_series_is_each_contract_once_with_its_first_and_latest_total_report_and_stale_flag():
    stored = sync.cftc_cot_series()
    keys = [(s.dataset, s.contract) for s in stored]
    assert len(keys) == len(set(keys)) > 1000
    assert keys == sorted(keys)
    assert {s.dataset for s in stored} >= set(_COT_GROUPS)  # CFTC-ADD datasets can land before their groups here
    assert sync.cftc_cot_series("cot_legacy_futures") == [s for s in stored if s.dataset == "cot_legacy_futures"]
    known = [s for s in stored if s.dataset in _COT_GROUPS]
    picked = [known[0], known[-1], *(s for s in known if s.contract in ("001602", "067651"))]
    assert len(picked) == 10  # 001602 and 067651 are in the 4 legacy and disaggregated datasets
    for s in picked:
        (row,) = query("SELECT min(as_of_date) AS first, max(as_of_date) AS latest FROM panels.snapshots"
                       " WHERE provider = 'cftc' AND dataset = $1 AND entity_id = $2 AND component_id = 'total'",
                       s.dataset, s.contract)
        assert (s.first_date, s.latest_date) == (row["first"], row["latest"])
        assert s.stale == ((today_et() - row["latest"]).days > cftc_cot._STALE_DAYS)
    assert not [s for s in picked if s.contract == "001602"][0].stale


def test_cftc_cot_is_the_tables_rows_for_each_group_and_a_shared_code_needs_the_dataset():
    start, end = today_et() - timedelta(days=60), today_et()
    for dataset, (contract, groups) in _COT_GROUPS.items():
        rows = query("SELECT as_of_date, component_id, measures FROM panels.snapshots WHERE provider = 'cftc'"
                     " AND dataset = $1 AND entity_id = $4 AND as_of_date BETWEEN $2 AND $3"
                     " ORDER BY as_of_date, component_id", dataset, start, end, contract)
        assert rows, f"no {contract} report in the last 60 days of {dataset}"
        served = sync.cftc_cot(contract, start, end, dataset=dataset)
        fields = [f for f in cftc_cot.CftcCotPosition.model_fields if f not in ("contract", "dataset", "date", "group")]
        expected = []
        for r in rows:
            measures = json.loads(r["measures"]) if isinstance(r["measures"], str) else r["measures"]
            expected.append((r["as_of_date"], r["component_id"],
                             *(None if measures.get(f) is None else Decimal(str(measures[f])) for f in fields)))
        assert [(p.date, p.group, *(getattr(p, f) for f in fields)) for p in served] == expected
        assert {p.group for p in served} == groups
        total = [p for p in served if p.group == "total"]
        assert total and all(p.traders and p.top4_net_long and p.top8_net_long and p.top4_net_long <= p.top8_net_long
                             for p in total)
    with pytest.raises(ValueError, match=r"^'001602' is a contract of \d+ datasets: give dataset="):
        sync.cftc_cot("001602", start, end)


@pytest.mark.parametrize(("sql", "args"), [
    (cftc_cot._SERIES_SQL, ("cot_legacy_futures",)), (cftc_cot._CONTRACT_SQL, ("001602",))])
def test_cftc_cot_queries_probe_the_primary_key_and_never_scan_the_table(sql, args):
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}", *args))
    assert "Seq Scan" not in plan and "snapshots_pkey" in plan, plan


def test_cftc_cot_has_no_trader_counts_before_2026_06_16():
    older = sync.cftc_cot("001602", date(2026, 5, 1), date(2026, 6, 15), dataset="cot_legacy_futures")
    assert older and {p.traders for p in older} == {None}


def test_cftc_cot_gives_no_rows_for_a_stale_contract():
    stale = next(s for s in sync.cftc_cot_series("cot_legacy_futures") if s.stale)
    # The table keeps its rows, but cftc_cot() does not give them.
    rows = query("SELECT count(*) AS n FROM panels.snapshots WHERE provider = 'cftc' AND dataset = $1"
                 " AND entity_id = $2 AND as_of_date = $3", stale.dataset, stale.contract, stale.latest_date)
    assert rows[0]["n"] > 0
    assert warned(sync.cftc_cot, stale.contract, stale.first_date, dataset=stale.dataset) == (
        [], [f"{stale.contract}: stale: last value {stale.latest_date}; not served"])


# usa_filings: indexed reads only on the 3.5M rows (2026-12-10), and never the raw_text column.
@pytest.mark.parametrize(("sql", "args"), [
    (usa_filings._TICKERS_SQL, ("", "CNOB")), (usa_filings._TICKERS_SQL, ("SITM", None)), (usa_filings._FORMS_SQL, ()), (usa_filings._TICKER_SQL, ("AAPL",)),
    (usa_filings._CIKS_SQL, ("AAPL",)), (usa_filings._FILINGS_SQL, ("AAPL", date(2020, 1, 1), date(2026, 12, 5), None)),
    (usa_filings._FILINGS_SQL, ("AAPL", date(2020, 1, 1), date(2026, 12, 5), ["10-K"]))])
def test_filings_queries_read_through_an_index_and_never_scan_the_table(sql, args):
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}", *args))
    assert "Seq Scan" not in plan and "Index" in plan, plan
    assert "raw_text" not in sql


def test_filings_series_is_each_ticker_once():
    tickers = sync.usa_filings_series()
    assert tickers == sorted(set(tickers)) and len(tickers) > 3000 and {"AAPL", "BRK-B", "GOOG", "GOOGL"} <= set(tickers)
    # The parts give the same rows in the same order as one scan of all the tickers.
    assert tickers == [r["ticker"] for r in query(usa_filings._TICKERS_SQL, "", None)]
    # A DISTINCT over all the rows reads the full table: compare one range of the ticker index.
    some = query("SELECT DISTINCT ticker FROM filings.filings WHERE ticker >= 'B' AND ticker < 'BB' ORDER BY 1")
    assert [t for t in tickers if "B" <= t < "BB"] == [r["ticker"] for r in some] != []


# The 36 forms that filings.filings permits: main repo db/migrations/146_filings_add_columns_sec_companies.sql
# (filings_form_type_check). "13F" is the legacy form of the rows before FIL-ADD: no row has it after the backfill
# (main repo migration 147 validates the CHECK).
_FILING_FORMS = {
    "4", "8-K", "10-Q", "10-K", "13F", "13F-HR", "13F-NT", "S-1", "S-3", "S-4",
    "DEF 14A", "20-F", "40-F", "SC 13D", "SC 13G", "SD", "6-K",
    "10-K/A", "10-Q/A", "8-K/A", "4/A", "13F-HR/A", "13F-NT/A", "13FCONP", "13FCONP/A",
    "13F-E", "13F-E/A", "20-F/A", "40-F/A", "6-K/A",
    "10-K405", "10-K405/A", "10-KT", "10-KT/A", "10-QT", "10-QT/A"}


def test_filings_13f_is_each_13f_form_of_the_ticker():
    start, end = date(2015, 1, 1), today_et()
    rows = query("SELECT accession_number, form_type FROM filings.filings WHERE ticker = 'BRK-B' AND form_type LIKE '13F%'"
                 " AND filed_date BETWEEN $1 AND $2 ORDER BY filed_date, accession_number", start, end)
    served = sync.usa_filings("brk-b", start, end, form="13f")
    assert [(f.accession_number, f.form) for f in served] == [tuple(r.values()) for r in rows] != []
    assert "13F" not in {f.form for f in served}  # the backfill wrote the SEC form on each row
    for form in {f.form for f in served}:
        assert sync.usa_filings("BRK-B", start, end, form=form) == [f for f in served if f.form == form]


def test_filings_is_the_tables_rows_of_the_ticker_and_the_form_filter_keeps_one_form():
    start, end = date(2024, 1, 1), today_et()
    rows = query("SELECT ticker, cik, form_type, filed_date, period_of_report, accession_number, filing_url, items,"
                 " acceptance_datetime, is_xbrl, size_bytes"
                 " FROM filings.filings WHERE ticker = 'AAPL' AND filed_date BETWEEN $1 AND $2"
                 " ORDER BY filed_date, accession_number", start, end)
    served = sync.usa_filings("aapl", start, end)
    assert [tuple(f.model_dump().values()) for f in served] == [tuple(r.values()) for r in rows]
    assert {f.form for f in served} >= {"10-K", "10-Q", "8-K", "4"} and {f.cik for f in served} == {"0000320193"}
    assert sync.usa_filings("AAPL", start, end, form="10-k") == [f for f in served if f.form == "10-K"] != []
    forms = sync._sync(usa_filings._forms)()
    assert forms == sorted(forms) and {"10-K", "10-Q", "4", "8-K", "13F-HR"} <= set(forms) <= _FILING_FORMS - {"13F"}
    with pytest.raises(ValueError, match=f"^'N-PORT' is not a stored form: use one of {re.escape(', '.join(forms))}$"):
        sync.usa_filings("AAPL", start, end, form="N-PORT")
    with pytest.raises(ValueError, match=r"^'AAPLX' is not a stored ticker"):  # between 2 stored tickers
        sync.usa_filings("AAPLX", start, end)


def test_filings_history_acceptance_time_and_items_are_the_ones_the_docstring_names():
    aapl = sync.usa_filings("AAPL", date(1990, 1, 1))
    # The history is complete from the start of EDGAR (FIL-ADD backfill, Coverage 2026-12-10).
    assert (aapl[0].filed_date, sync.usa_filings("JPM", date(1990, 1, 1))[0].filed_date) == (date(1994, 1, 26),
                                                                                         date(1994, 1, 21))
    by_number = {f.accession_number: f for f in aapl}
    late = by_number["0000912057-02-029692"]  # accepted after the cut-off: filed on the next business day
    assert (late.form, late.filed_date, str(late.acceptance_datetime)) == (
        "8-K", date(2002, 8, 5), "2002-08-02 18:59:57-04:00")
    early = by_number["0001181431-09-033919"]  # a "4" with a filing date before the acceptance
    assert (early.form, early.filed_date, str(early.acceptance_datetime)) == (
        "4", date(2009, 7, 2), "2009-07-05 16:07:43-04:00")
    assert all(f.acceptance_datetime.tzinfo == EASTERN for f in aapl if f.acceptance_datetime)
    # The SEC gives only a date for the older filings: 00:00 ET, for AAPL to April 2002.
    midnight = {(f.filed_date < date(2002, 5, 1), f.acceptance_datetime is not None
                 and f.acceptance_datetime.time() == time(0)) for f in aapl}
    assert midnight == {(True, True), (False, False)}
    # items only on an 8-K: the old codes before 2004-08-23, the new codes from that date.
    assert all((f.items is not None) == (f.form in ("8-K", "8-K/A")) for f in aapl)
    old = {i for f in aapl if f.items and f.filed_date < date(2004, 8, 23) for i in f.items}
    new = {i for f in aapl if f.items and f.filed_date >= date(2004, 8, 23) for i in f.items}
    assert old and old <= {str(n) for n in range(1, 14)}
    assert new and all(re.fullmatch(r"\d\.\d\d", i) for i in new)


def test_filings_sql_keeps_each_form_of_a_list_of_forms():
    # usa_filings() sends 2 or more forms only for "13F", and a ticker can hold 1 13F form. Thus this test sends 2 forms.
    start, end = date(2024, 1, 1), today_et()
    read = sync._sync(usa_filings._filings)
    every = read("AAPL", start, end, None)
    picked = read("AAPL", start, end, ["10-K", "10-Q"])
    assert picked == [r for r in every if r["form"] in ("10-K", "10-Q")]
    assert {r["form"] for r in picked} == {"10-K", "10-Q"}


# feeds: 871 events on 2026-12-05, thus a full read is cheap. The direct SQL is the reference.
def test_events_series_is_each_feed_of_the_table():
    rows = query("SELECT provider, dataset, count(*) AS events, min(event_date) AS first_date,"
                 " max(event_date) AS latest_date FROM feeds.events GROUP BY 1, 2 ORDER BY 1, 2")
    assert [s.model_dump() for s in sync.usa_events_series()] == [dict(r) for r in rows]
    assert {(r["provider"], r["dataset"]) for r in rows} >= {
        ("fda", "drug_enforcement"), ("nhtsa", "vehicle_recalls"), ("sec", "press_releases")}


def test_events_are_the_tables_rows_with_their_tickers_and_the_payload_only_on_request():
    rows = query("SELECT e.provider, e.dataset, e.event_uid, e.event_date, e.event_type, e.title, e.summary, e.url,"
                 " coalesce((SELECT array_agg(t.ticker ORDER BY t.ticker) FROM feeds.event_tickers t"
                 " WHERE t.provider = e.provider AND t.event_uid = e.event_uid), '{}') AS tickers, e.payload"
                 " FROM feeds.events e ORDER BY e.event_date, e.provider, e.event_uid")
    served = sync.usa_events()
    assert [e.model_dump() for e in served] == [{**r, "tickers": list(r["tickers"]), "payload": None} for r in rows]
    with_payload = sync.usa_events(provider="SEC", start=date(2026, 11, 1), payload=True)
    expected = [r for r in rows if r["provider"] == "sec" and r["event_date"] >= date(2026, 11, 1)]
    assert [e.payload for e in with_payload] == [json.loads(r["payload"]) for r in expected] != []
    assert set(with_payload[0].payload or ()) == {"title", "link", "description", "pub_date", "guid"}


def test_events_filter_by_feed_and_ticker_and_raise_on_an_unknown_one():
    linked = {r["event_uid"] for r in query("SELECT event_uid FROM feeds.event_tickers WHERE ticker = 'TSLA'")}
    tesla = sync.usa_events(ticker="tsla")
    assert {e.event_uid for e in tesla} == linked != set() and {e.provider for e in tesla} == {"nhtsa"}
    fda = sync.usa_events(" FDA", date(2026, 10, 1), date(2026, 10, 31))
    assert fda != [] and {(e.provider, e.dataset) for e in fda} == {("fda", "drug_enforcement")}
    assert all(date(2026, 10, 1) <= e.event_date <= date(2026, 10, 31) and e.url is None for e in fda)
    with pytest.raises(ValueError, match="^'cftc' is not a stored provider: use one of fda, nhtsa, sec$"):
        sync.usa_events(provider="cftc")
    with pytest.raises(ValueError, match="^'AAPL' is not a ticker of a stored event"):
        sync.usa_events(ticker="AAPL")


# holdings: fund_disclosures (5.2M rows) and etf_holdings_history (3,586,724) are read only through an index; the direct
# SQL of each test reads one symbol through an index too. etf_nport_filings is small (11,944 rows).
@pytest.mark.parametrize(("sql", "args"), [
    (holdings._FUNDS_SQL, ()), (holdings._FUND_REPORTS_SQL, (["VWITX", "ABALX"],)), (holdings._FUND_REPORT_SQL, ("VWITX", date(2026, 12, 5))),
    (holdings._FUND_HOLDINGS_SQL, ("VWITX", date(2026, 7, 31))), (holdings._ETF_REPORT_SQL, ("AGG", date(2026, 12, 5))),
    (holdings._ETF_HOLDINGS_SQL, ("AGG", date(2026, 8, 31)))])
def test_holdings_queries_read_through_an_index_and_never_scan_the_table(sql, args):
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}", *args))
    assert "Seq Scan" not in plan and "Index" in plan, plan


@pytest.mark.parametrize(("sql", "args"), [(holdings._FUNDS_SQL, ()), (holdings._FUND_REPORTS_SQL, (["VWITX", "ABALX"],))])
def test_the_fund_list_reads_only_the_index_of_the_sec_rows(sql, args):
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}", *args))
    assert plan.count("using uq_fund_disclosures_edgar_line") == 2, plan


def _fmp_only_funds():
    """The funds of holdings.fund_disclosures with FMP rows only, found with a query: no stored fund is named in this
    public file."""
    # A loose index scan of the partial index on the FMP rows (fund_symbol, ...) WHERE source = 'fmp'.
    rows = query("WITH RECURSIVE f(s) AS (SELECT min(fund_symbol) FROM holdings.fund_disclosures WHERE source = 'fmp'"
                 " UNION ALL SELECT (SELECT min(fund_symbol) FROM holdings.fund_disclosures WHERE source = 'fmp'"
                 " AND fund_symbol > f.s) FROM f WHERE f.s IS NOT NULL) SELECT s FROM f WHERE s IS NOT NULL")
    sec = {f.symbol for f in sync.usa_fund_holdings_series()}
    fmp_only = sorted(r["s"] for r in rows if r["s"] not in sec)
    assert fmp_only
    return fmp_only


@pytest.mark.parametrize("fund", ["VWITX", "ABALX"])
def test_fund_holdings_series_gives_the_sec_reports_of_each_fund(fund):
    funds = {s.symbol: s for s in sync.usa_fund_holdings_series()}
    row = query("SELECT count(DISTINCT report_date) AS reports, min(report_date) AS first_date,"
                " max(report_date) AS latest_date FROM holdings.fund_disclosures"
                " WHERE fund_symbol = $1 AND source = 'edgar'", fund)[0]
    assert funds[fund].model_dump() == {"symbol": fund, **dict(row)}
    assert len(funds) > 180 and list(funds) == sorted(funds) and not set(_fmp_only_funds()) & set(funds)


def _check_quote(usd, eur, stored, served, day):
    """Each value of eur is the value of usd times the last USDEUR close on or before day."""
    rate = sync.forex("USD", "EUR", day - timedelta(days=7), day)[-1]
    assert [(getattr(h, served), h.quote, h.quote_date) for h in eur] == [
        (None if getattr(h, stored) is None else _fxconv.times(getattr(h, stored), rate.close), "EUR", rate.date)
        for h in usd]


def test_fund_holdings_are_the_sec_lines_of_the_latest_report_on_or_before_the_date():
    first = next(s.first_date for s in sync.usa_fund_holdings_series() if s.symbol == "VWITX")
    latest = query("SELECT max(report_date) AS d FROM holdings.fund_disclosures"
                   " WHERE fund_symbol = 'VWITX' AND source = 'edgar' AND report_date <= $1", today_et())[0]["d"]
    rows = query("SELECT * FROM holdings.fund_disclosures WHERE fund_symbol = 'VWITX' AND report_date = $1"
                 " AND source = 'edgar' ORDER BY line_no", latest)
    served = sync.usa_fund_holdings(" vwitx ")
    assert [h.model_dump() for h in served] == [{k: r.get(k) for k in holdings.FundHolding.model_fields} for r in rows] != []
    assert [h.line_no for h in served] == list(range(1, len(served) + 1))
    _check_quote(served, sync.usa_fund_holdings("VWITX", quote="EUR"), "value_usd", "value_quote", latest)
    assert {h.report_date for h in sync.usa_fund_holdings("VWITX", latest - timedelta(days=1))} == {
        query("SELECT max(report_date) AS d FROM holdings.fund_disclosures WHERE fund_symbol = 'VWITX'"
              " AND source = 'edgar' AND report_date < $1", latest)[0]["d"]}
    with pytest.raises(ValueError, match=f"^VWITX has no report on or before {first - timedelta(days=1)}$"):
        sync.usa_fund_holdings("VWITX", first - timedelta(days=1))
    fmp_only = _fmp_only_funds()[0]
    with pytest.raises(ValueError, match=rf"^'{fmp_only}' is not a stored fund: use one from usa_fund_holdings_series\(\)$"):
        sync.usa_fund_holdings(fmp_only)


def test_etf_holdings_series_is_the_stored_reports_of_the_history():
    etfs = {s.symbol: s for s in sync.usa_etf_holdings_series()}
    # The ETFs with an amendment (a second filing for one report) or a filing in error, and 2 large ones.
    odd = [r["symbol"] for r in query("SELECT DISTINCT symbol FROM holdings.etf_nport_filings"
                                      " WHERE form_type <> 'NPORT-P' OR status <> 'stored'")]
    rows = query("SELECT symbol, count(DISTINCT as_of_date) AS reports, min(as_of_date) AS first_date,"
                 " max(as_of_date) AS latest_date FROM holdings.etf_holdings_history WHERE symbol = ANY($1)"
                 " GROUP BY symbol ORDER BY symbol", [*odd, "AGG", "IUSB"])
    assert [etfs[r["symbol"]].model_dump() for r in rows] == [dict(r) for r in rows]
    assert {"AGG", "IUSB"} <= {r["symbol"] for r in rows} and len(odd) > 50
    assert not set(odd) - {r["symbol"] for r in rows} & set(etfs)  # an ETF with no stored report is not listed
    fmp = query("SELECT symbol FROM holdings.etf_holdings WHERE source = 'fmp' ORDER BY symbol LIMIT 1")[0]["symbol"]
    assert len(etfs) > 4000 and list(etfs) == sorted(etfs) and fmp not in etfs
    with pytest.raises(ValueError, match=rf"^'{fmp}' is not a stored etf: use one from usa_etf_holdings_series\(\)$"):
        sync.usa_etf_holdings(fmp)


def test_etf_holdings_are_every_line_of_the_report_on_or_before_the_date():
    on = date(2026, 5, 15)
    filing = query("SELECT as_of_date, rows_stored FROM holdings.etf_nport_filings WHERE symbol = 'IUSB'"
                   " AND status = 'stored' AND as_of_date <= $1 ORDER BY as_of_date DESC, filed_date DESC LIMIT 1", on)[0]
    rows = query("SELECT * FROM holdings.etf_holdings_history WHERE symbol = 'IUSB' AND as_of_date = $1"
                 " ORDER BY line_no", filing["as_of_date"])
    served = sync.usa_etf_holdings("iusb", on)
    assert [h.model_dump() for h in served] == [{k: r.get(k) for k in holdings.EtfHolding.model_fields} for r in rows] != []
    _check_quote(served, sync.usa_etf_holdings("IUSB", on, quote="EUR"), "market_value", "market_value", filing["as_of_date"])
    assert len(served) == filing["rows_stored"] and {h.as_of_date for h in served} == {filing["as_of_date"]}
    assert sync.usa_etf_holdings("AGG")[0].as_of_date == next(
        s.latest_date for s in sync.usa_etf_holdings_series() if s.symbol == "AGG")


# ownership: institutional_holdings (1.8M rows) is read only through its index on (cik, date) or on symbol; the direct
# SQL of each test does the same. institutional_filer_performance is small (5,293 rows).
@pytest.mark.parametrize(("sql", "args"), [
    (ownership._TICKER_REPORT_SQL, ("AAPL", date(2026, 12, 6))),
    (ownership._FILER_HOLDINGS_SQL, ("0001067983", date(2026, 9, 30))),
    (ownership._TICKER_HOLDINGS_SQL, ("AAPL", date(2026, 9, 30)))])
def test_ownership_queries_read_the_large_table_through_an_index(sql, args):
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}", *args))
    assert "Seq Scan on institutional_holdings " not in plan and "idx_institutional_holdings" in plan, plan


# Each (cik, quarter) of institutional_holdings with a skip scan of its (cik, date) index, and the source of one row of
# it: the main repo writes a quarter from one source only. 5 s with a cold cache, thus a limit of 30 s.
_SEC_QUARTERS_SQL = """
WITH RECURSIVE f AS (
  (SELECT cik FROM ownership.institutional_holdings ORDER BY cik LIMIT 1)
  UNION ALL
  SELECT (SELECT h.cik FROM ownership.institutional_holdings h WHERE h.cik > f.cik ORDER BY h.cik LIMIT 1)
    FROM f WHERE f.cik IS NOT NULL
), q AS (
  SELECT cik, (SELECT max(date) FROM ownership.institutional_holdings h WHERE h.cik = f.cik) AS date
    FROM f WHERE cik IS NOT NULL
  UNION ALL
  SELECT q.cik, (SELECT max(date) FROM ownership.institutional_holdings h WHERE h.cik = q.cik AND h.date < q.date)
    FROM q WHERE q.date IS NOT NULL
), s AS (
  SELECT cik, date, (SELECT source FROM ownership.institutional_holdings h
                      WHERE h.cik = q.cik AND h.date = q.date LIMIT 1) AS source
    FROM q WHERE date IS NOT NULL
)
SELECT cik, count(*) AS quarters, min(date) AS first_date, max(date) AS latest_date
  FROM s WHERE source = 'edgar' GROUP BY cik ORDER BY cik
"""


async def _slow_query(sql):
    async with _db.connection() as conn, conn.transaction(readonly=True):
        await conn.execute("SET LOCAL statement_timeout = '30s'")
        return await conn.fetch(sql)


def test_institutional_holdings_series_is_the_sec_quarters_of_each_filer():
    served = sync.usa_institutional_holdings_series()
    assert [f.model_dump(exclude={"filer_name"}) for f in served] == [
        dict(r) for r in sync._sync(_slow_query)(_SEC_QUARTERS_SQL)]
    assert len(served) >= 70 and len({f.cik for f in served}) == len(served) and all(f.filer_name for f in served)


def test_a_filer_gives_its_sec_positions_in_its_latest_quarter_on_or_before_the_date():
    berkshire = next(f for f in sync.usa_institutional_holdings_series() if f.cik == "0001067983")
    rows = query("SELECT * FROM ownership.institutional_holdings WHERE cik = $1 AND date = $2 AND source = 'edgar'"
                 " ORDER BY value DESC NULLS LAST, security_cusip, share_type, put_call_share",
                 berkshire.cik, berkshire.latest_date)
    served = sync.usa_institutional_holdings(" 1067983 ")
    assert [h.model_dump() for h in served] == [
        {k: r.get(k) for k in ownership.InstitutionalHolding.model_fields} for r in rows] != []
    assert {h.filer_name for h in served} == {berkshire.filer_name}
    _check_quote(served, sync.usa_institutional_holdings("1067983", quote="EUR"), "value", "value", berkshire.latest_date)
    total = query("SELECT market_value FROM ownership.institutional_filer_performance WHERE cik = $1 AND date = $2",
                  berkshire.cik, berkshire.latest_date)[0]["market_value"]
    assert sum(h.value for h in served if not h.put_call_share and h.value is not None) == total  # in US dollars, as the derived total
    earlier = sync.usa_institutional_holdings(berkshire.cik, date=berkshire.latest_date - timedelta(days=1))
    assert {h.date for h in earlier} == {query(
        "SELECT max(date) AS d FROM ownership.institutional_holdings WHERE cik = $1 AND date < $2 AND source = 'edgar'",
        berkshire.cik, berkshire.latest_date)[0]["d"]}
    before = berkshire.first_date - timedelta(days=1)
    with pytest.raises(ValueError, match=f"^0001067983 has no SEC 13F report on or before {before}$"):
        sync.usa_institutional_holdings(berkshire.cik, date=before)
    with pytest.raises(ValueError, match="^'0000000001' is not a filer of a stored SEC 13F report$"):
        sync.usa_institutional_holdings("0000000001")


def test_a_ticker_gives_the_sec_position_of_each_filer_in_the_latest_quarter():
    berkshire = next(f for f in sync.usa_institutional_holdings_series() if f.cik == "0001067983")
    on = berkshire.latest_date
    rows = query("SELECT * FROM ownership.institutional_holdings WHERE symbol = 'AAPL' AND date = $1 AND source = 'edgar'"
                 " ORDER BY value DESC NULLS LAST, cik, security_cusip, share_type, put_call_share", on)
    served = sync.usa_institutional_holdings(ticker=" aapl ", date=on)
    assert [h.model_dump() for h in served] == [
        {k: r.get(k) for k in ownership.InstitutionalHolding.model_fields} for r in rows] != []
    assert len({h.cik for h in served}) > 10
    before = query("SELECT max(date) AS d FROM ownership.institutional_filer_performance WHERE source = 'edgar'"
                   " AND date < $1", on)[0]["d"]  # the SEC quarter before on, of any filer
    assert {h.date for h in sync.usa_institutional_holdings(ticker="AAPL", date=on - timedelta(days=1))} == {before}
    first = min(f.first_date for f in sync.usa_institutional_holdings_series()) - timedelta(days=1)
    with pytest.raises(ValueError, match=f"^AAPL has no SEC 13F report on or before {first}$"):
        sync.usa_institutional_holdings(ticker="AAPL", date=first)
    both = sync.usa_institutional_holdings("1067983", "AAPL", on)
    assert [h.model_dump() for h in both] == [h.model_dump() for h in served if h.cik == berkshire.cik] != []
    # An SEC quarter in which only the FMP rows hold the ticker gives no row.
    mine = sorted({h.symbol for h in sync.usa_institutional_holdings("1067983") if h.symbol})
    (gap,) = query("SELECT f.symbol, f.date FROM ownership.institutional_holdings f WHERE f.source = 'fmp' AND f.symbol = ANY($1)"
                   " AND f.date IN (SELECT date FROM ownership.institutional_filer_performance WHERE source = 'edgar')"
                   " AND NOT EXISTS (SELECT 1 FROM ownership.institutional_holdings e WHERE e.symbol = f.symbol"
                   " AND e.date = f.date AND e.source = 'edgar') LIMIT 1", mine)
    assert sync.usa_institutional_holdings(ticker=gap["symbol"], date=gap["date"]) == []
    # A ticker that has only FMP rows is not a ticker of the function.
    (only,) = query("SELECT f.symbol FROM ownership.institutional_holdings f WHERE f.source = 'fmp' AND f.symbol IS NOT NULL"
                    " AND NOT EXISTS (SELECT 1 FROM ownership.institutional_holdings e WHERE e.symbol = f.symbol"
                    " AND e.source = 'edgar') LIMIT 1")
    with pytest.raises(ValueError, match=f"^{re.escape(repr(only['symbol']))} is not a ticker of a stored SEC 13F report$"):
        sync.usa_institutional_holdings(ticker=only["symbol"])


# usa_industry: filings.filings (1.9M rows) is read through its ticker index. The filed_date index walks the table.
def test_industry_reads_filings_through_the_ticker_index():
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {usa_industry._INDUSTRY_SQL}", "AAPL"))
    assert "idx_filings_ticker" in plan and "idx_filings_filed" not in plan and "Seq Scan on filings " not in plan, plan


def test_industries_is_the_sec_sic_list_with_the_companies_of_each_code():
    rows = query("SELECT sic_code, industry_title, office FROM filings.industry_classification WHERE source = 'edgar'"
                 " ORDER BY sic_code::int")
    served = sync.usa_industries()
    assert [r.model_dump(exclude={"companies"}) for r in served] == [dict(r) for r in rows] and len(served) >= 400
    assert next(r for r in served if r.sic_code == "3571").industry_title == "ELECTRONIC COMPUTERS"
    joined = query("SELECT count(*) AS n FROM filings.sec_companies c JOIN filings.industry_classification i"
                   " ON i.sic_code = c.sic AND i.source = 'edgar'")[0]["n"]
    if query("SELECT EXISTS (SELECT 1 FROM filings.sec_companies) AS loaded")[0]["loaded"]:
        assert sum(r.companies or 0 for r in served) == joined
    else:  # 0 rows until FIL-ADD PR-B (2026-12-06)
        assert {r.companies for r in served} == {None}


def test_industry_gives_the_sic_code_of_the_cik_of_a_ticker():
    aapl = sync.usa_industry(" aapl ")
    assert (aapl.ticker, aapl.cik, aapl.name, aapl.sic_code, aapl.industry_title, aapl.note) == (
        "AAPL", "0000320193", "Apple Inc.", "3571", "ELECTRONIC COMPUTERS", None)
    # XOM filed under 0000034088 until 2026-07-01, then under its new holding company.
    assert sync.usa_industry("XOM").cik == "0002115436"
    with pytest.raises(ValueError, match="^no company in filings.sec_companies or filings.filings has the ticker 'ZZZZ9'$"):
        sync.usa_industry("ZZZZ9")


# Coverage 2026-12-09 finding A: these 3 raised ValueError then. On 2026-12-11 VRSA and TLWR have filings too.
def test_industry_finds_a_ticker_of_sec_companies_with_no_filing():
    assert query("SELECT count(*) AS n FROM filings.filings WHERE ticker = 'PFBC'")[0]["n"] == 0
    pfbc = sync.usa_industry("PFBC")  # a bank that files with its bank regulator: SEC gives no SIC code
    assert (pfbc.cik, pfbc.name, pfbc.sic_code, pfbc.industry_title, pfbc.note) == (
        "0001492165", "Preferred Bank", None, None, None)
    got = [sync.usa_industry(t) for t in ("VRSA", "TLWR")]
    assert [(r.cik, r.name, r.sic_code) for r in got] == [
        ("0002100848", "Versa Bancorp", "6029"), ("0002140859", "Talawar Tx Inc.", "2836")]


# The fallback SQL and the empty table: the SQL runs on XOM (a ticker that does not change soon) and on an empty
# filings.sec_companies (its state before 2026-12-09).
_NO_SEC_COMPANIES = ("(SELECT NULL::text AS cik, NULL::text AS name, NULL::text AS sic, NULL::text[] AS tickers"
                     " WHERE false)")


def test_industry_fallback_sql_takes_the_cik_of_the_latest_filing():
    xom = {"ticker": "XOM", "cik": "0002115436", "name": "ExxonMobil Holdings Corp", "sic_code": "2911",
           "industry_title": "PETROLEUM REFINING", "office": "Office of Energy & Transportation", "loaded": True,
           "sec_tickers": ["XOM"]}
    assert [dict(r) for r in query(usa_industry._INDUSTRY_SQL, "XOM")] == [xom]
    sql = usa_industry._INDUSTRY_SQL.replace("filings.sec_companies", _NO_SEC_COMPANIES)
    assert sql != usa_industry._INDUSTRY_SQL
    assert [dict(r) for r in query(sql, "XOM")] == [
        {**xom, "name": None, "sic_code": None, "industry_title": None, "office": None, "loaded": False,
         "sec_tickers": None}]


def test_industries_gives_no_company_counts_while_sec_companies_is_empty():
    sql = usa_industry._INDUSTRIES_SQL.replace("filings.sec_companies", _NO_SEC_COMPANIES)
    assert sql.count(_NO_SEC_COMPANIES) == 2
    rows = query(sql)
    assert len(rows) >= 400 and {r["companies"] for r in rows} == {None}


def test_industry_gives_the_highest_cik_for_a_ticker_in_2_sec_companies_rows():
    # No ticker is in 2 rows on 2026-12-11, so the SQL runs on 2 made-up rows, the old CIK first.
    rows = ("(VALUES ('0000000001', 'OLD', '2836', ARRAY['DUP', 'X']), ('0000000002', 'NEW', '6029', ARRAY['DUP']))"
            " AS c(cik, name, sic, tickers)")
    sql = usa_industry._SEC_TICKER_SQL.replace("filings.sec_companies c", rows)
    assert sql != usa_industry._SEC_TICKER_SQL
    assert [(r["cik"], r["sic_code"], r["industry_title"]) for r in query(sql, "DUP")] == [
        ("0000000002", "6029", "COMMERCIAL BANKS, NEC")]
    assert [r["cik"] for r in query(sql, "X")] == ["0000000001"]


# usa_insider_trades: the Form 4 index comes from filings.filings. No SEC call here: only the stored URLs are read.
def test_insider_index_of_stored_form_4s_gives_raw_xml_urls_of_the_same_accession():
    index = sync._sync(insider._index)("AAPL", "0000320193", date(2026, 1, 1), date(2026, 12, 1), frozenset({"4", "4/A"}))
    assert len(index) > 10
    assert {cik for cik, _, _, _ in index} == {"0000320193"}
    for _, acc, _, url in index:
        raw = raw_xml_url(url)
        assert raw is not None, url  # I2: each 2026 Form 4 has an XML document
        assert raw.split("/")[-2] == acc.replace("-", ""), url  # I3


def test_ciks_of_a_ticker_are_each_cik_of_its_stored_filings_with_its_first_and_last_day():
    rows = query("SELECT cik, filed_date FROM filings.filings WHERE ticker = 'XOM' ORDER BY filed_date")
    got = sync._sync(usa_filings._ciks)("XOM")
    days = {cik: [r["filed_date"] for r in rows if r["cik"] == cik] for cik in {r["cik"] for r in rows}}
    assert got == {cik: (of[0], of[-1]) for cik, of in days.items()}
    assert {"0000034088", "0002115436"} <= set(got) and got["0000034088"][1] == date(2026, 7, 1)


# usa_filing_numbers: the cache version is the newest filing with XBRL of the CIK (an index read). No SEC call here.
def test_filing_numbers_version_is_the_newest_xbrl_filing_of_the_cik_from_the_ticker_index():
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {filing_numbers._NEWEST_XBRL_SQL}", "AAPL", "0000320193"))
    assert "idx_filings_ticker" in plan and "idx_filings_filed" not in plan and "Seq Scan on filings " not in plan, plan
    newest = sync._sync(filing_numbers._newest_xbrl)("AAPL", "0000320193")
    assert newest is not None and re.fullmatch(r"0\d{9}-\d{2}-\d{6}", newest)
    row = query("SELECT form_type, is_xbrl, filed_date FROM filings.filings WHERE ticker = $1 AND accession_number = $2",
                "AAPL", newest)[0]
    assert row["is_xbrl"] and row["filed_date"] >= date(2026, 11, 1)  # AAPL files a 10-K, 10-Q or 8-K each quarter
    assert sync._sync(filing_numbers._newest_xbrl)("AAPL", "0000000001") is None


# market (Functions market): stock() reads market.daily_prices through its primary key (ticker, date, region).
def test_stock_is_the_table_adjusted_for_splits_with_no_step_on_the_day_of_a_split():
    # The newest forward split of AAPL, found with a query: no stored date or ratio is named in this public file.
    (split,) = query("SELECT date, numerator, denominator FROM market.stock_splits WHERE ticker = 'AAPL'"
                     " AND numerator > denominator AND date <= $1 ORDER BY date DESC LIMIT 1", today_et())
    start, end = split["date"] - timedelta(days=7), split["date"] + timedelta(days=7)
    bars = sync._sync(stock.stock)("aapl", start, end)
    rows = query("SELECT * FROM market.daily_prices WHERE ticker = 'AAPL' AND date >= $1 AND date <= $2 ORDER BY date",
                 start, end)
    keep = ("date", "split_factor", "currency")
    prices = ("open", "high", "low", "close")
    bars = [b for b in bars if not b.filled]
    assert bars and [[getattr(b, k) for k in keep] for b in bars] == [[r[k] for k in keep] for r in rows]
    # The split factor gives each stored price and the stored volume back.
    assert [[round(getattr(b, k) / b.split_factor, 12) for k in prices] for b in bars] == [[r[k] for k in prices] for r in rows]
    assert [round((b.volume or 0) * b.split_factor) for b in bars] == [r["volume"] for r in rows]
    assert {(b.quote, b.quote_date) for b in bars} == {(None, None)}
    before = [b for b in bars if b.date < split["date"]][-1]
    after = next(b for b in bars if b.date >= split["date"])
    ratio = Decimal(split["denominator"]) / Decimal(split["numerator"])
    assert abs(before.split_factor / after.split_factor - ratio) < Decimal("0.001")
    assert before.close is not None and after.close is not None  # no quote
    assert Decimal("0.9") < after.close / before.close < Decimal("1.1")  # the day of the split is a normal day


def test_stock_sql_marks_the_days_of_the_holds_on_made_up_rows():
    """The SQL of stock() on made-up rows in place of the two tables: the limits of each range."""
    made_up = """
WITH prices AS (
  SELECT t AS ticker, d::date AS date, 'us' AS region, 1 AS open, 1 AS high, 1 AS low, 1 AS close, 1 AS volume,
         1 AS split_factor, 1 AS total_return_factor, 'USD' AS currency
    FROM unnest(ARRAY['ZZA', 'ZZB', 'ZZC', 'ZZD']) t, generate_series(DATE '2020-01-01', DATE '2020-01-10', '1 day') d),
made_up_holds (ticker, bad_from, first_good_day, part, lifted_on) AS (VALUES
  ('ZZA', NULL::date, DATE '2020-01-04', 'all', NULL::date), ('ZZA', NULL, DATE '2020-01-06', 'return', NULL),
  ('ZZB', DATE '2020-01-03', DATE '2020-01-05', 'all', NULL), ('ZZB', DATE '2020-01-04', DATE '2020-01-07', 'all', NULL),
  ('ZZC', NULL, DATE '2020-01-09', 'all', DATE '2020-02-01'), ('ZZC', DATE '2020-01-08', DATE '9999-12-31', 'return', NULL),
  ('ZZD', NULL, DATE '2020-01-04', 'step', NULL)),
made_up_dividends (ticker, ex_date, dividend, adj_dividend) AS (VALUES
  ('ZZA', DATE '2020-01-05', 4, 2), ('ZZB', DATE '2020-01-06', 3, NULL)),
made_up_calendar (date, closed_markets) AS (VALUES
  (DATE '2020-01-07', ARRAY['jp']), (DATE '2020-01-09', ARRAY['jp', 'us']), (DATE '2020-01-10', ARRAY['us']))
"""
    checked = date(2020, 1, 9)  # the bar of the 9th does not count, the one of the 10th does
    sql = made_up + stock._STOCK_SQL.replace("WITH closed", ", closed").replace("reference.master_calendar", "made_up_calendar").replace("market.daily_prices", "prices").replace("market.price_holds", "made_up_holds")
    sql = sql.replace("market.dividends", "made_up_dividends")
    rows = query(sql, ["ZZA", "ZZB", "ZZC", "ZZD"], date(2020, 1, 1), date(2020, 1, 31), checked)
    assert len(rows) == 36  # no bar on the 9th; an overlap gives no bar two times
    assert [(r["ticker"], r["date"].day) for r in rows if r["before_step"]] == [("ZZD", 1), ("ZZD", 2), ("ZZD", 3)]
    assert [(r["ticker"], r["date"].day, r["listed"], r["adj_listed"]) for r in rows if r["listed"]] == [
        ("ZZA", 5, 4, 2), ("ZZB", 6, 3, 3)]
    days = {r["date"].day for start, end in ((18, 31), (-9, -7)) for r in query(  # 10 more days on each side
        sql, ["ZZD"], date(2020, 1, 1) + timedelta(start - 1), date(2020, 1, 1) + timedelta(end - 1), checked)}
    assert days == {1, 2, 3, 8, 10}
    # The last bar before these 10 days, but only when no bar is in the 10 days before start.
    for start, want in ((21, [10]), (20, [10]), (18, [8, 10]), (40, [10])):
        first = date(2020, 1, 1) + timedelta(start - 1)
        assert [r["date"].day for r in query(sql, ["ZZD"], first, first, checked)] == want
    # A closed day is not the last bar before the 10 days. The newest bar after them, but only when no bar is in them.
    assert [r["date"].day for r in query(sql, ["ZZD"], date(2020, 1, 20), date(2020, 1, 20), date(2020, 1, 10))] == [8]
    for end, want in ((-12, [10]), (-10, [10]), (-9, [1]), (-8, [1, 2])):
        first = date(2020, 1, 1) + timedelta(end - 1)
        assert [r["date"].day for r in query(sql, ["ZZD"], first, first, checked)] == want
    held = {(t, part): [r["date"].day for r in rows if (r["ticker"], r["held"]) == (t, part)]
            for t in ("ZZA", "ZZB", "ZZC", "ZZD") for part in ("all", "return")}
    assert {k: days for k, days in held.items() if days} == {  # a day in both parts counts as 'all'
        ("ZZA", "all"): [1, 2, 3], ("ZZA", "return"): [4, 5], ("ZZB", "all"): [3, 4, 5, 6], ("ZZC", "return"): [8, 10]}


def test_the_login_can_read_the_rows_of_price_holds():
    """Row security can hide rows with no error: stock() would then give the wrong days with no warning."""
    row = query("SELECT relrowsecurity FROM pg_class WHERE oid = to_regclass('market.price_holds')")
    assert row and not row[0]["relrowsecurity"], "market.price_holds is missing, or its row security is on"
    # A lifted row stays in the table, thus a right table is never empty.
    assert query("SELECT 1 FROM market.price_holds LIMIT 1"), "market.price_holds has no row"


@pytest.mark.parametrize("part", ["all", "return"])
def test_stock_is_the_table_less_the_wrong_part_of_the_active_holds(part):
    # No ticker is named here: it comes from the table, and a message of a failed check names none.
    # A fault that ended, if possible of some days only: thus right days are on both sides. No other part hides them.
    held = query("""
SELECT ticker FROM market.price_holds h
 WHERE lifted_on IS NULL AND part = $1 AND first_good_day < DATE '9999-12-31'
   AND NOT EXISTS (SELECT 1 FROM market.price_holds o
                    WHERE o.ticker = h.ticker AND o.lifted_on IS NULL AND o.part <> h.part)
 ORDER BY bad_from IS NULL, ticker LIMIT 1""", part)
    if not held:
        pytest.skip(f"market.price_holds has no active row of a fault that ended, for {part} only")
    ticker = held[0]["ticker"]
    holds = query("SELECT bad_from, first_good_day, part FROM market.price_holds WHERE ticker = $1 AND lifted_on IS NULL",
                  ticker)
    stored = query("SELECT date FROM market.daily_prices WHERE ticker = $1 AND region = 'us' ORDER BY date", ticker)
    calendar = {r["date"] for r in query(stock._CLOSED_SQL, stored[0]["date"], today_et())}
    stored = [r for r in stored if r["date"] > stock._CHECKED_TO or r["date"] not in calendar]  # the others do not count
    bad = {p: {r["date"] for r in stored for h in holds if h["part"] == p
               and (h["bad_from"] or date.min) <= r["date"] < h["first_good_day"]} for p in ("all", "return")}
    rows, texts = warned(sync.stock, ticker, date(1990, 1, 1))
    days = [r["date"] for r in stored]
    bars = [b for b in rows if b.close is not None and not b.filled]
    holes = [b.date for b in rows if b.close is None and b.date not in set(days) | calendar]
    weekdays = {days[0] + timedelta(i) for i in range((days[-1] - days[0]).days + 1)}
    weekdays = {d for d in weekdays if d.weekday() < 5}
    first = {days[0]} | {b for a, b in itertools.pairwise(days) if a in bad["all"]}  # no bar before it: no return at all
    hidden = bad["return"] | {b for a, b in itertools.pairwise(days) if a in bad["return"]}  # the day after too
    faults = {b.date for b in bars if b.total_return is None} - hidden - first  # a dividend below 0, or one that comes back
    right = [b.date for b in bars] == [d for d in days if d not in bad["all"]]
    right &= weekdays <= {b.date for b in rows} and {b.date for b in rows} - weekdays <= calendar
    right &= {b.date for b in rows if b.filled} == {b.date for b in rows} & calendar - {b.date for b in bars}
    right &= any("no stored bar" in t for t in texts) == bool(holes)
    texts = [t for t in texts if "no stored bar" not in t]
    right &= {b.date for b in bars if b.price_return is None} == first - bad["all"]
    right &= {b.date for b in bars if b.total_return is None} == (hidden | faults | first) - bad["all"]
    right &= (f"{ticker} ({len(faults)} day" in "".join(texts)) == bool(faults)
    assert right, "stock() is not the table less the wrong part of the holds"
    some = bool(bad[part]) and len(stored) > len(bad[part])
    named = len(texts) == 1 and {"all": "gives no prices on days", "return": "gives no adjusted_close, dividend_return"}[part] in texts[0]
    assert some and named, "a hold with no stored day, no right day, or no warning for it"


def test_stock_in_eur_is_the_usd_price_times_the_forex_rate_of_the_day_or_the_carry():
    start, end = _last_days(30)
    usd = {b.date: b for b in sync.stock("AAPL", start, end)}
    rate = {r.date: r for r in sync.forex("USD", "EUR", start - commodities.FX_LOOKBACK, end)}
    eur = sync.stock("aapl", start, end, quote="eur")
    times = Context(prec=forex.SIG_DIGITS).multiply
    assert eur and [b.date for b in eur] == list(usd)
    for b in eur:
        if b.filled:
            continue  # the converted row before it
        day, u = max(d for d in rate if d <= b.date), usd[b.date]
        r = rate[day]
        rate_open = r.open if day == b.date and r.open is not None else r.close
        assert u.open is not None and u.close is not None  # no quote
        assert (b.open, b.close, b.high, b.low, b.quote, b.quote_date) == (
            times(u.open, rate_open), times(u.close, r.close), None, None, "EUR", day)
        assert (b.volume, b.split_factor, b.currency) == (usd[b.date].volume, usd[b.date].split_factor, "USD")


def test_stock_newest_bar_has_a_split_factor_of_1_and_an_unknown_ticker_raises():
    bars = sync._sync(stock.stock)("AAPL", today_et() - timedelta(days=10))
    assert bars and bars[-1].split_factor == 1
    with pytest.raises(ValueError, match="market.daily_prices has no ticker 'ZZZZQ'"):
        sync._sync(stock.stock)("ZZZZQ", date(2026, 1, 1))


def test_stock_returns_are_the_steps_of_the_stored_prices_with_the_dividends():
    # MSFT over 5 years: no stored value is named here. The returns give the change of adjusted_close, and the days with a
    # dividend_return are the listed ex-dates, each with the listed amount.
    start, end = _last_days(5 * 365)
    bars = sync.stock("MSFT", start, end)
    bars = [b for b in bars if not b.filled]
    assert len(bars) > 1200 and all(b.price_return + b.dividend_return == b.total_return for b in bars)
    stored = {r["date"]: r for r in query("SELECT date, close, split_factor, total_return_factor FROM market.daily_prices"
                                          " WHERE ticker = 'MSFT' AND date >= $1 AND date <= $2", start, end)}
    a, b = stored[bars[0].date], stored[bars[-1].date]
    whole = b["close"] * b["split_factor"] * b["total_return_factor"] / (a["close"] * a["split_factor"] * a["total_return_factor"])
    assert abs(bars[-1].adjusted_close / bars[0].adjusted_close / whole - 1) < Decimal("1e-9")
    assert abs(math.prod(1 + x.total_return for x in bars[1:]) / whole - 1) < Decimal("0.002")
    dividend = {r["ex_date"]: r["adj_dividend"] for r in query(
        "SELECT ex_date, adj_dividend FROM market.dividends WHERE ticker = 'MSFT' AND ex_date >= $1 AND ex_date <= $2", start, end)}
    assert {x.date for x in bars if x.dividend_return} == set(dividend) and len(dividend) >= 19
    for x, y in itertools.pairwise(bars):
        if y.date in dividend:
            assert x.close and y.dividend_return == round(dividend[y.date] / x.close, 10)


def test_stock_has_a_row_for_each_weekday_and_a_copy_on_the_closed_days():
    # A long history: the calendar must have each special closed day too.
    start, end = date(1990, 1, 2), date(2025, 12, 31)
    rows, texts = warned(sync.stock, "AAPL", start, end)
    days = {r["date"] for r in query("SELECT date FROM market.daily_prices WHERE ticker = 'AAPL' AND date <= $1", end)}
    every = [d for i in range((end - start).days + 1) if (d := start + timedelta(i)).weekday() < 5]
    assert [b.date for b in rows] == every and not [t for t in texts if "no stored bar" in t]
    assert {b.date for b in rows if b.filled} == set(every) - days
    assert {date(2001, 9, 11), date(2012, 10, 29), date(2025, 1, 9), date(2025, 12, 25)} <= set(every) - days
    for a, b in itertools.pairwise(rows):
        if b.filled:
            assert (b.open, b.high, b.low, b.close, b.adjusted_close, b.split_factor) == (
                *[a.close] * 4, a.adjusted_close, a.split_factor) and (b.volume, b.price_return, b.total_return) == (0, 0, 0)


def test_stock_and_splits_of_a_list_are_the_rows_of_one_call_for_each_ticker():
    start, tickers = today_et() - timedelta(days=31), ("AAPL", "BRK-B", "MSFT")
    with pytest.warns(UserWarning, match="^market.daily_prices has no ticker 'ZZZZQ': no bars for it$"):
        bars = sync._sync(stock.stock)(["msft", "ZZZZQ", "BRK.B", "AAPL"], start)
    assert bars == [b for t in tickers for b in sync._sync(stock.stock)(t, start)]
    assert {b.ticker for b in bars} == set(tickers)
    got = sync._sync(splits.splits)(["msft", "ZZZZQ", "BRK.B", "AAPL"])
    assert got and got == [s for t in tickers for s in sync._sync(splits.splits)(t)]


def test_stock_reads_are_index_backed():
    assert ["ticker", "date", "region"] in [r["cols"] for r in query(_INDEX_COLUMNS_SQL, "market", "daily_prices")]
    many = [r["ticker"] for r in query("SELECT ticker FROM reference.tickers WHERE is_active ORDER BY ticker LIMIT 100")]
    for sql, args in ((stock._STOCK_SQL, (["AAPL"], date(2000, 1, 1), date(2026, 12, 1), stock._CHECKED_TO)),
                      (stock._STOCK_SQL, (many, today_et() - timedelta(days=31), today_et(), stock._CHECKED_TO)),
                      (stock._STOCK_SQL, (many, date(2015, 3, 2), date(2015, 3, 31), stock._CHECKED_TO)),
                      (stock._CLOSED_SQL, (date(1990, 1, 1), today_et()))):
        plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}", *args))
        # The empty partitions of future years (2027 to 2035 on 2026-12-19) get a Seq Scan of 0 rows; price_holds is small.
        seq = [t for t in re.findall(r"Seq Scan on (\S+)", plan) if t != "price_holds"]
        assert "Index" in plan and all(int(t[-4:]) > today_et().year for t in seq), plan


# market (Functions market): dividends() reads market.dividends through its unique index (ticker, ex_date).
def test_dividends_is_the_table_with_the_later_splits_in_adj_dividend():
    got = sync._sync(dividends.dividends)("aapl", date(2020, 1, 1), date(2020, 12, 31))
    rows = query("SELECT * FROM market.dividends WHERE ticker = 'AAPL' AND ex_date >= $1 AND ex_date <= $2"
                 " ORDER BY ex_date", date(2020, 1, 1), date(2020, 12, 31))
    keep = ("ex_date", "record_date", "payment_date", "declaration_date", "dividend", "adj_dividend", "yield_pct",
            "frequency")
    assert got and [d.model_dump(include=set(keep)) for d in got] == [{k: r[k] for k in keep} for r in rows]
    # dividend / adj_dividend is the product of the ratios of the later splits (no stored value is named here).
    later = sync._sync(splits.splits)("AAPL")
    for d in got:
        if d.dividend and d.adj_dividend:
            expected = Decimal(1)
            for sp in later:
                if sp.date > d.ex_date:
                    expected *= Decimal(sp.numerator) / Decimal(sp.denominator)
            assert d.dividend / d.adj_dividend == expected, d.ex_date
    assert sync._sync(dividends.dividends)("ZZZZQ") == []


def test_dividends_read_is_index_backed():
    assert ["ticker", "ex_date"] in [r["cols"] for r in query(_INDEX_COLUMNS_SQL, "market", "dividends")]
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {dividends._DIVIDENDS_SQL}", "AAPL", date.min, date.max))
    assert "Seq Scan" not in plan and "dividends_ticker_ex_date_key" in plan, plan


# market (Functions market): splits() reads market.stock_splits through its unique index (ticker, date).
def test_splits_is_the_table():
    got = sync._sync(splits.splits)("aapl", date(2000, 1, 1), date(2020, 12, 31))
    assert got and {s.ticker for s in got} == {"AAPL"} and all(s.numerator > 0 and s.denominator > 0 for s in got)
    in_range = query("SELECT date, numerator, denominator FROM market.stock_splits WHERE ticker = 'AAPL'"
                     " AND date >= $1 AND date <= $2 ORDER BY date", date(2000, 1, 1), date(2020, 12, 31))
    assert [s.model_dump(exclude={"ticker"}) for s in got] == [dict(r) for r in in_range]  # both bounds apply
    rows = query("SELECT date, numerator, denominator FROM market.stock_splits WHERE ticker = 'AAPL' ORDER BY date")
    assert [s.model_dump(exclude={"ticker"}) for s in sync._sync(splits.splits)("AAPL")] == [dict(r) for r in rows]
    assert sync._sync(splits.splits)("ZZZZQ") == []


def test_splits_read_is_index_backed():
    assert ["ticker", "date"] in [r["cols"] for r in query(_INDEX_COLUMNS_SQL, "market", "stock_splits")]
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {splits._SPLITS_SQL}", ["AAPL", "MSFT"], date.min, date.max))
    assert "Seq Scan" not in plan and "stock_splits_ticker_date_key" in plan, plan


# market (Functions market): sector_pe() and sector_performance() read one sector through the index (sector, date).
@pytest.mark.parametrize(("fn", "sql", "table", "value"), [
    (sector.sector_pe, sector._PE_SQL, "sector_pe_history", "pe"),
    (sector.sector_performance, sector._PERFORMANCE_SQL, "sector_performance_history", "average_change")])
def test_sector_functions_are_the_table(fn, sql, table, value):
    start, end = _last_days(10)
    got = sync._sync(fn)("technology", start, end)
    # table and value are constants of this test.
    rows = query(f"SELECT sector, exchange, date, {value} FROM market.{table} WHERE sector = 'Technology'"  # noqa: S608
                 " AND date >= $1 AND date <= $2 ORDER BY date, exchange", start, end)
    assert got and [r.model_dump() for r in got] == [dict(r) for r in rows]
    assert {r.exchange for r in got} == set(sector.EXCHANGES)
    assert {r.exchange for r in sync._sync(fn)("Technology", start, end, "nyse")} == {"NYSE"}
    names = {r["sector"] for r in query(f"SELECT DISTINCT sector FROM market.{table}")}  # noqa: S608 - 220k rows
    assert names == set(sector.SECTORS)
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}", "Technology", start, end, None))
    assert "Seq Scan" not in plan and f"idx_{table}_sector_date" in plan, plan


# market (Functions market): valuation() reads market.valuation_snapshots through its unique index (ticker, date).
def test_valuation_is_the_table_on_trading_days():
    start, end = _last_days(20)
    got = sync._sync(valuation.valuation)("aapl", start, end)
    rows = query("SELECT * FROM market.valuation_snapshots WHERE ticker = 'AAPL' AND date >= $1 AND date <= $2"
                 " ORDER BY date", start, end)
    keep = ("date", "trailing_pe", "peg_ratio", "price_to_book", "price_to_sales", "ev_to_ebitda", "ev_to_revenue",
            "enterprise_value", "market_cap", "reported_currency")
    assert got and [r.model_dump(include=set(keep)) for r in got] == [{k: r[k] for k in keep} for r in rows]
    assert {r.date.weekday() for r in got} <= {0, 1, 2, 3, 4}  # MARKET-CLEAN c1: trading days only
    assert sync._sync(valuation.valuation)("ZZZZQ") == []


def test_valuation_read_is_index_backed():
    assert ["ticker", "date"] in [r["cols"] for r in query(_INDEX_COLUMNS_SQL, "market", "valuation_snapshots")]
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {valuation._VALUATION_SQL}", "AAPL", date.min, date.max))
    assert "Seq Scan" not in plan and "valuation_snapshots_ticker_date_key" in plan, plan


# market (Functions market): enterprise_values() reads market.enterprise_values through its unique index
# (ticker, period, date).
def test_enterprise_values_is_the_table_and_its_parts_add_up():
    got = sync._sync(enterprise_values.enterprise_values)("aapl", date(2016, 1, 1), date(2020, 12, 31))
    rows = query("SELECT * FROM market.enterprise_values WHERE ticker = 'AAPL' AND period = 'annual'"
                 " AND date >= $1 AND date <= $2 ORDER BY date", date(2016, 1, 1), date(2020, 12, 31))
    keep = ("date", "stock_price", "number_of_shares", "market_capitalization", "minus_cash", "add_total_debt",
            "enterprise_value")
    assert got and [r.model_dump(include=set(keep)) for r in got] == [{k: r[k] for k in keep} for r in rows]
    assert len({r.date.month for r in got}) == 1  # one fiscal year end (no stored date is named here)
    for r in got:
        assert r.enterprise_value is not None and r.market_capitalization is not None
        assert r.minus_cash is not None and r.add_total_debt is not None
        assert abs(r.enterprise_value - (r.market_capitalization - r.minus_cash + r.add_total_debt)) < 1
    assert sync._sync(enterprise_values.enterprise_values)("ZZZZQ") == []


def test_enterprise_values_read_is_index_backed():
    assert ["ticker", "period", "date"] in [r["cols"] for r in query(_INDEX_COLUMNS_SQL, "market", "enterprise_values")]
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {enterprise_values._ENTERPRISE_VALUES_SQL}", "AAPL", date.min, date.max))
    assert "Seq Scan" not in plan and "enterprise_values_ticker_period_date_key" in plan, plan
