"""Read-only checks of growth.py against prod: the index of each read and the rows of the table. Skipped when there is no
.env."""
import pytest

from arora_data import _db, growth, sync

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
    assert [r.model_dump() for r in served] == [{k: r[k] for k in model.model_fields} for r in rows]
    assert len(served) >= 10 and {r["source"] for r in rows} == {"fmp"}


def test_growth_quarterly_rows_are_one_quarter_of_each_fiscal_year():
    # The finding of the module text: the key has the quarter now, but the rows are not fetched again. When they are,
    # this fails and the text must change.
    served = sync._sync(growth.financial_growth)("JPM", "quarterly")
    assert len({r.fiscal_year for r in served}) == len(served) >= 10
