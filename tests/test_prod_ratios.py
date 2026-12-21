"""Read-only checks of ratios.py against prod: the index of each read and the rows of the table. Skipped when there is no
.env."""
import pytest

from arora_data import _db, ratios, sync

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


# ratios: each read uses the unique index that starts with ticker. A ticker has 30 TTM rows at most.
RATIOS = [(ratios.financial_ratios, ratios._RATIOS_SQL, "financial_ratios", ratios.FinancialRatios),
          (ratios.financial_ratios_ttm, ratios._RATIOS_TTM_SQL, "financial_ratios_ttm", ratios.FinancialRatiosTtm),
          (ratios.key_metrics, ratios._METRICS_SQL, "key_metrics", ratios.KeyMetrics),
          (ratios.key_metrics_ttm, ratios._METRICS_TTM_SQL, "key_metrics_ttm", ratios.KeyMetricsTtm)]


@pytest.mark.parametrize(("fn", "sql", "table", "model"), RATIOS)
def test_ratios_read_the_index_and_give_every_column_but_the_load_columns(fn, sql, table, model):
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}", "AAPL"))
    assert f"{table}_ticker_" in plan and "Seq Scan" not in plan, plan
    columns = query("SELECT column_name::text AS c FROM information_schema.columns"
                    " WHERE table_schema = 'fundamentals' AND table_name = $1", table)
    assert {r["c"] for r in columns} - set(model.model_fields) == {"id", "source", "ingested_at"}


@pytest.mark.parametrize(("fn", "sql", "table", "model"), RATIOS)
def test_ratios_give_the_rows_of_the_table_oldest_first(fn, sql, table, model):
    order = "fiscal_year" if "fiscal_year" in model.model_fields else "date"
    rows = query(f"SELECT * FROM fundamentals.{table} WHERE ticker = 'AAPL' ORDER BY {order}")  # noqa: S608 - constants only
    served = sync._sync(fn)(" aapl ")
    assert [r.model_dump() for r in served] == [{k: r[k] for k in model.model_fields} for r in rows]
    assert len(served) >= 10 and {r["source"] for r in rows} == {"fmp"}
    assert {r.get("period", "annual") for r in rows} == {"annual"}
