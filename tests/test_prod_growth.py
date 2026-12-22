"""Read-only checks of growth.py against prod: the index of each read and the rows of the table. Skipped when there is no
.env."""
from collections import Counter

import pytest

from arora_data import _db, _fxconv, growth, sync

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


# growth: each read uses the unique index (ticker, period, fiscal_year).
GROWTH = [(growth._GROWTH_SQL, "financial_growth", growth.FinancialGrowth),
          (growth._OWNER_SQL, "owner_earnings", growth.OwnerEarnings)]


@pytest.mark.parametrize(("sql", "table", "model"), GROWTH)
def test_growth_reads_the_index_and_gives_every_column_but_the_load_columns(sql, table, model):
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}", "AAPL", "quarterly"))
    assert f"{table}_ticker_period_fiscal_year_quarter_key" in plan and "Seq Scan" not in plan, plan
    columns = query("SELECT column_name::text AS c FROM information_schema.columns"
                    " WHERE table_schema = 'fundamentals' AND table_name = $1", table)
    assert {r["c"] for r in columns} - set(model.model_fields) == {"id", "source", "ingested_at"}


@pytest.mark.parametrize(("call", "table", "model", "period"), [
    (growth.financial_growth, "financial_growth", growth.FinancialGrowth, "annual"),
    (growth.owner_earnings, "owner_earnings", growth.OwnerEarnings, "quarterly")])
def test_growth_gives_the_rows_of_the_table_oldest_first(call, table, model, period):
    rows = query(f"SELECT * FROM fundamentals.{table} WHERE ticker = 'AAPL' AND period = $1"  # noqa: S608 - a constant table
                 " ORDER BY fiscal_year, fiscal_quarter", period)
    served = sync._sync(call)(" aapl ")
    stored = [k for k in model.model_fields if k not in _fxconv.ADDED]
    assert [r.model_dump(include=set(stored)) for r in served] == [{k: r[k] for k in stored} for r in rows]
    assert len(served) >= 10 and {r["source"] for r in rows} == {"fmp"}


@pytest.mark.parametrize("call", [lambda t: growth.financial_growth(t, "quarterly"), growth.owner_earnings],
                         ids=["financial_growth", "owner_earnings"])
def test_growth_quarterly_rows_are_fiscal_quarters(call):
    # The main repo fetched the quarters again on 2026-12-21 (growth step 3): fiscal_quarter 1 to 4, at most 4 rows in
    # one fiscal year. An older row (fiscal_quarter 0) stays only with no quarter row of the same fiscal year and date.
    served = sync._sync(call)("JPM")
    quarters = [r for r in served if r.fiscal_quarter]
    per_year = Counter(r.fiscal_year for r in quarters)
    assert quarters and {r.fiscal_quarter for r in quarters} == {1, 2, 3, 4} and max(per_year.values()) == 4
    assert len({(r.fiscal_year, r.fiscal_quarter) for r in quarters}) == len(quarters)
    keys = {(r.fiscal_year, r.date) for r in quarters}
    assert all((r.fiscal_year, r.date) not in keys for r in served if r.fiscal_quarter == 0)