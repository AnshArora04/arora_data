"""Read-only checks of usa_beneficial_ownership() against prod. Skipped when there is no login. The asserts print no FMP
values. Each query reads gov.beneficial_ownership (about 693,000 rows) only through its (symbol, filing_date) index."""
import datetime as dt
import warnings

import pytest

from arora_data import _db, usa_beneficial_ownership as bo, sync

pytestmark = pytest.mark.skipif(not _db._found_dsn(), reason="no login")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def test_a_ticker_gives_each_filing_of_the_range_and_no_old_copy():
    start, end = dt.date(2015, 1, 1), dt.date(2026, 12, 19)
    got = sync._sync(bo.usa_beneficial_ownership)("aapl", start, end, own_only=False)
    # The filings and the rows of their newest read, counted by SQL. All urls of this range have an accession number.
    (n,) = query("SELECT count(*) AS stored, count(DISTINCT (f, filing_date)) AS filings, count(DISTINCT (f, filing_date, "
                 "name_of_reporting_person, amount_beneficially_owned)) FILTER (WHERE ingested_at = newest) AS newest FROM "
                 "(SELECT *, max(ingested_at) OVER (PARTITION BY f, filing_date) AS newest FROM (SELECT *, substring(url "
                 "FROM '/data/[0-9]+/([0-9]{18})/') AS f FROM gov.beneficial_ownership WHERE symbol = 'AAPL' AND "
                 "filing_date BETWEEN $1 AND $2) a) b", start, end)
    numbers = {(bo._ACCESSION.findall(r.url or "")[0], r.filing_date) for r in got}
    assert len(numbers) == n["filings"] and len(got) == n["newest"] < n["stored"]
    assert [r.filing_date for r in got] == sorted(r.filing_date for r in got)
    assert {r.symbol for r in got} == {"AAPL"}


def test_the_read_uses_the_symbol_index():
    sql = bo._SQL.replace("$1", "'{AAPL}'::text[]").replace("$2", "'2020-01-01'::date").replace("$3", "'2026-12-19'::date")
    plan = "\n".join(r[0] for r in query("EXPLAIN " + sql))
    assert "Index Scan" in plan and "Seq Scan" not in plan, plan


def test_a_ticker_with_rows_only_under_other_ciks_gives_a_warning_not_a_silent_empty_list():
    # The ticker comes from prod at run time, thus no FMP fact is in this file.
    found = query("SELECT p.ticker FROM reference.company_profiles p WHERE p.cik IS NOT NULL AND EXISTS (SELECT 1 FROM "
                  "gov.beneficial_ownership b WHERE b.symbol = p.ticker) AND NOT EXISTS (SELECT 1 FROM "
                  "gov.beneficial_ownership b JOIN reference.company_profiles q ON b.symbol = q.ticker WHERE q.cik = p.cik "
                  "AND b.cik = p.cik) ORDER BY 1 LIMIT 1")
    if not found:
        pytest.skip("each ticker has rows under its present CIK")
    ticker = found[0]["ticker"]
    with pytest.warns(UserWarning, match="are not given"):
        assert sync._sync(bo.usa_beneficial_ownership)(ticker) == []
    day = sync._sync(bo.usa_beneficial_ownership)(ticker, own_only=False)[0].filing_date
    with pytest.warns(UserWarning, match=f"[(]{day} to {day}[)] are not given"):
        assert sync._sync(bo.usa_beneficial_ownership)(ticker, day, day) == []


def test_a_year_of_a_ticker_with_a_quiet_history_gives_no_warning():
    # A bank has reports about many issuers, thus one year alone can look like a changed CIK.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        own = sync._sync(bo.usa_beneficial_ownership)("JPM")
        for year in sorted({own[0].filing_date.year, own[len(own) // 2].filing_date.year, own[-1].filing_date.year}):
            got = sync._sync(bo.usa_beneficial_ownership)("JPM", dt.date(year, 1, 1), dt.date(year, 12, 31))
            assert got == [r for r in own if r.filing_date.year == year] != []


def test_the_default_keeps_the_rows_with_the_cik_of_the_ticker():
    # Operator decision of 2026-12-20: own_only=True keeps the schedules about the company (its CIK in
    # reference.company_profiles). A bank files schedules about other issuers, thus its default list is shorter.
    for ticker in ("AAPL", "JPM"):
        (profile,) = query("SELECT cik FROM reference.company_profiles WHERE ticker = $1", ticker)
        every = sync._sync(bo.usa_beneficial_ownership)(ticker, own_only=False)
        own = sync._sync(bo.usa_beneficial_ownership)(ticker)
        assert own and own == [r for r in every if r.cik == profile["cik"]]
    assert len(own) < len(every)  # JPM


def test_two_tickers_of_one_company_give_one_list_and_a_ticker_with_no_cik_joins_nothing():
    goog, googl = (sync._sync(bo.usa_beneficial_ownership)(t) for t in ("GOOG", "GOOGL"))
    assert goog == googl and {r.symbol for r in goog} == {"GOOG", "GOOGL"}
    assert {r["ticker"] for r in query(bo._CIK_SQL, "GOOG")} >= {"GOOG", "GOOGL"}
    for r in query("SELECT ticker FROM reference.company_profiles WHERE cik IS NULL OR cik = '' ORDER BY 1 LIMIT 1"):
        assert query(bo._CIK_SQL, r["ticker"]) == []
