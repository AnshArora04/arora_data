"""Read-only checks of company_profiles() against prod. Skipped when there is no .env. The
asserts print no FMP values."""
from datetime import timedelta

import pytest

from arora_data import _db, _fxconv, profiles, sync
from arora_data.dates import EASTERN

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def test_one_ticker_is_the_row_of_the_table():
    (got,) = sync._sync(profiles.company_profiles)("aapl")
    row = query("SELECT ticker, cik, isin, ingested_at FROM reference.company_profiles WHERE ticker = 'AAPL'")[0]
    assert (got.ticker, got.cik, got.isin) == (row["ticker"], row["cik"], row["isin"])
    assert got.as_of == row["ingested_at"].astimezone(EASTERN).date()


def test_all_tickers_gives_every_row_once():
    got = sync._sync(profiles.company_profiles)()
    assert len(got) == query("SELECT count(*) AS n FROM reference.company_profiles")[0]["n"]
    assert [p.ticker for p in got] == sorted({p.ticker for p in got})


def test_one_ticker_reads_the_ticker_index():
    plan = "\n".join(r[0] for r in query("EXPLAIN " + profiles._PROFILE_SQL.replace("$1", "'AAPL'")))
    assert "Index Scan" in plan and "Seq Scan" not in plan, plan


def test_a_quote_converts_the_3_amounts_with_the_as_of_rate():
    # Integration wave 3: price, market_cap and last_dividend times forex(currency, "EUR") at the close of as_of, or of
    # the latest earlier day, at most 7 days back. The asserts compare the values; they print none.
    (usd,) = sync._sync(profiles.company_profiles)("AAPL")
    (eur,) = sync._sync(profiles.company_profiles)("aapl", quote="eur")
    assert usd.currency == "USD" and eur.quote == "EUR" and eur.quote_date is not None
    assert timedelta(0) <= usd.as_of - eur.quote_date <= _fxconv.MAX_CARRY
    rate = {r.date: r.close for r in sync.forex("USD", "EUR", eur.quote_date, eur.quote_date)}[eur.quote_date]
    for f in profiles._AMOUNTS.money:
        stored = getattr(usd, f)
        assert getattr(eur, f) == (None if stored is None else _fxconv.times(stored, rate)), f
    assert (eur.beta, eur.volume, eur.average_volume) == (usd.beta, usd.volume, usd.average_volume)
