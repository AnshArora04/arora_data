"""Read-only checks of consensus.py against prod: the index of each read and the rows of the table. Skipped when there is
no login."""
import pytest

from arora_data import _db, consensus, sync

pytestmark = pytest.mark.skipif(not _db._found_dsn(), reason="no login")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


@pytest.mark.parametrize(("sql", "index"), [
    (consensus._ESTIMATES_SQL, "consensus_estimates_ticker_fiscal_year_fiscal_quarter_estim_key"),
    (consensus._SURPRISES_SQL, "earnings_surprises_ticker_date_key")])
def test_consensus_reads_use_the_unique_index(sql, index):
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}", "AAPL"))
    assert index in plan and "Seq Scan" not in plan, plan


def test_consensus_estimates_give_the_newest_read_of_each_fiscal_year():
    # A ticker with 2 reads of one fiscal year, and the newest read has the earlier estimate_date: the read day must win.
    ticker = query("SELECT a.ticker FROM estimates.consensus_estimates a JOIN estimates.consensus_estimates b"
                   " USING (ticker, fiscal_year, fiscal_quarter) WHERE a.estimate_date < b.estimate_date"
                   " AND a.ingested_at > b.ingested_at AND fiscal_quarter = 0 LIMIT 1")[0]["ticker"]
    rows = query("SELECT * FROM estimates.consensus_estimates WHERE ticker = $1 AND fiscal_quarter = 0", ticker)
    newest = {}
    for r in sorted(rows, key=lambda r: (r["ingested_at"], r["estimate_date"])):
        newest[r["fiscal_year"]] = r
    served = sync._sync(consensus.consensus_estimates)(f" {ticker.lower()} ")
    fields = consensus.ConsensusEstimate.model_fields
    assert [r.model_dump() for r in served] == [
        {k: newest[key][k] for k in fields} | ({} if newest[key]["analyst_count"] != 0 else {
            "revenue_estimate": None, "ebitda_estimate": newest[key]["ebitda_estimate"] or None})
        for key in sorted(newest)]
    assert len(rows) > len(served) > 0
    columns = query("SELECT column_name::text AS c FROM information_schema.columns"
                    " WHERE table_schema = 'estimates' AND table_name = 'consensus_estimates'")
    assert {r["c"] for r in columns} - set(fields) == {"id", "source"}


def test_a_quarter_row_is_left_out_also_when_its_read_is_newer():
    # Each stored row is there again as quarter 4 of the same day, with a newer read: the rows of the years must not change.
    table = "estimates.consensus_estimates"
    columns = ("ticker, fiscal_year, {} AS fiscal_quarter, estimate_date, revenue_estimate, ebitda_estimate, eps_estimate,"
               " analyst_count, {} AS ingested_at")
    both = (f"(SELECT {columns.format('fiscal_quarter', 'ingested_at')} FROM {table} WHERE ticker = $1 UNION ALL"  # noqa: S608 - constants only
            f" SELECT {columns.format('4', 'now()')} FROM {table} WHERE ticker = $1)")
    years = query(consensus._ESTIMATES_SQL, "AAPL")
    assert years and query(consensus._ESTIMATES_SQL.replace(table, both), "AAPL") == years


def test_the_warning_compares_each_past_year_with_the_statement_nearest_to_its_date():
    # Both tables have this ticker; the function must join the same years as this test does by hand.
    ticker = "AAPL"
    incomes = query("SELECT period_end_date AS day, revenue FROM fundamentals.income_statements"
                    " WHERE ticker = $1 AND period = 'annual' AND revenue > 0", ticker)
    joined = {r["fiscal_year"]: (r["estimate_date"], r["revenue"]) for r in query(consensus._ESTIMATES_SQL, ticker)}
    wanted = {}
    for year, (day, _) in joined.items():
        near = [r for r in incomes if abs((r["day"] - day).days) <= 45]
        wanted[year] = min(near, key=lambda r: abs((r["day"] - day).days))["revenue"] if near else None
    assert {year: revenue for year, (_, revenue) in joined.items()} == wanted
    assert sum(revenue is not None for revenue in wanted.values()) >= 3


def test_earnings_surprises_give_the_rows_of_the_table_oldest_first():
    ticker = query("SELECT ticker FROM estimates.earnings_surprises GROUP BY ticker HAVING count(*) >= 2 LIMIT 1")[0]["ticker"]
    rows = query("SELECT * FROM estimates.earnings_surprises WHERE ticker = $1 ORDER BY date", ticker)
    served = sync._sync(consensus.earnings_surprises)(ticker)
    fields = consensus.EarningsSurprise.model_fields
    assert [r.model_dump() for r in served] == [{k: r[k] for k in fields} for r in rows]
    assert len(served) >= 2 and {r["source"] for r in rows} == {"fmp"}
    columns = query("SELECT column_name::text AS c FROM information_schema.columns"
                    " WHERE table_schema = 'estimates' AND table_name = 'earnings_surprises'")
    assert {r["c"] for r in columns} - set(fields) == {"id", "source", "ingested_at"}
