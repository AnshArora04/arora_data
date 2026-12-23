"""Read-only checks of industry_pe_history() and industry_performance_history() against prod. Skipped when there is no
.env. Each table has about 1.74M rows, thus each read here uses an index or a LIMIT."""
from datetime import date, timedelta

import pytest

from arora_data import _db, industry_history, sync

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")

FUNCTIONS = [(industry_history.industry_pe_history, industry_history._PE_SQL, "industry_pe_history", "pe"),
             (industry_history.industry_performance_history, industry_history._PERFORMANCE_SQL,
              "industry_performance_history", "average_change")]
# The names of a table: one index probe for each name (a skip scan of the index on industry), not a scan of all rows.
_NAMES_SQL = """
WITH RECURSIVE t AS (
  (SELECT industry FROM market.{table} ORDER BY industry LIMIT 1)
  UNION ALL
  SELECT (SELECT industry FROM market.{table} WHERE industry > t.industry ORDER BY industry LIMIT 1) FROM t
   WHERE t.industry IS NOT NULL)
SELECT industry FROM t WHERE industry IS NOT NULL
"""


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


@pytest.mark.parametrize(("fn", "sql", "table", "value"), FUNCTIONS)
def test_the_industries_are_the_names_of_the_table(fn, sql, table, value):
    names = [r["industry"] for r in query(_NAMES_SQL.format(table=table))]
    assert len(names) == len(set(names)) and set(names) == set(industry_history.INDUSTRIES)


@pytest.mark.parametrize(("fn", "sql", "table", "value"), FUNCTIONS)
def test_the_newer_market_holidays_have_no_row(fn, sql, table, value):
    # The docstring says so for each day after 2023-02-20, and a reader compounds average_change over all the rows.
    for day in (date(2024, 5, 27), date(2025, 1, 9), date(2025, 12, 25), date(2026, 9, 7), date(2026, 11, 26)):
        got = sync._sync(fn)("Biotechnology", day - timedelta(days=7), day + timedelta(days=7))
        assert got and day not in {r.date for r in got}


@pytest.mark.parametrize(("fn", "sql", "table", "value"), FUNCTIONS)
def test_one_industry_is_the_table_with_its_none_rows(fn, sql, table, value):
    # An industry with a None row and NYSE rows in the 2 weeks to that row, found with a query: no stored fact is named
    # in this public file. table and value are constants of this test; each query reads the (industry, date) index.
    industry, day = next((r["industry"], r["date"]) for r in (
        r for n in industry_history.INDUSTRIES
        for r in query(f"SELECT industry, date FROM market.{table} WHERE industry = $1 AND {value} IS NULL"  # noqa: S608
                       " ORDER BY date DESC LIMIT 1", n))
        if query(f"SELECT 1 FROM market.{table} WHERE industry = $1 AND exchange = 'NYSE'"  # noqa: S608
                 f" AND {value} IS NOT NULL AND date >= $2 AND date <= $3 LIMIT 1",
                 r["industry"], r["date"] - timedelta(days=14), r["date"]))
    start = day - timedelta(days=14)
    rows = query(f"SELECT industry, exchange, date, {value} FROM market.{table}"  # noqa: S608
                 " WHERE industry = $1 AND date >= $2 AND date <= $3 ORDER BY date, exchange", industry, start, day)
    got = sync._sync(fn)(f"  {industry.upper()} ", start, day)
    assert got and [r.model_dump() for r in got] == [dict(r) for r in rows]
    assert any(getattr(r, value) is None for r in got) and any(getattr(r, value) is not None for r in got)
    nyse = sync._sync(fn)(industry, start, day, "nyse")
    assert nyse and [r.model_dump() for r in nyse] == [dict(r) for r in rows if r["exchange"] == "NYSE"]
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}", industry, start, day, None))
    assert "Seq Scan" not in plan and f"idx_{table}_industry_date" in plan, plan


@pytest.mark.parametrize(("fn", "sql", "table", "value"), FUNCTIONS)
def test_an_industry_with_no_amex_rows_gives_no_rows_and_no_error(fn, sql, table, value):
    # An industry with no AMEX rows, found with a query: no stored fact is named in this public file. table is a
    # constant of this test; each query reads the (industry, date) index.
    name = next((n for n in industry_history.INDUSTRIES
                 if not query(f"SELECT 1 FROM market.{table} WHERE industry = $1 AND exchange = 'AMEX' LIMIT 1", n)  # noqa: S608
                 and query(f"SELECT 1 FROM market.{table} WHERE industry = $1 LIMIT 1", n)), None)  # noqa: S608
    assert name is not None
    first = query(f"SELECT min(date) AS d FROM market.{table} WHERE industry = $1", name)[0]["d"]  # noqa: S608
    assert sync._sync(fn)(name, first, exchange="AMEX") == []
    others = {r.exchange for r in sync._sync(fn)(name, first)}
    assert others and "AMEX" not in others
