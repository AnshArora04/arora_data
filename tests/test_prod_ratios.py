"""Read-only checks of ratios.py against prod: the index of each read and the rows of the table. Skipped when there is no
.env."""
import warnings
from datetime import timedelta
from decimal import Decimal

import pytest

from arora_data import _db, _fxconv, growth, ratios, sync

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
    # Main repo migration 156 adds fiscal_quarter to the 2 annual tables: 0 in each annual row, thus not in the model.
    added = {"fiscal_quarter"} if "period" in model.model_fields else set()
    assert {r["c"] for r in columns} - set(model.model_fields) - added == {"id", "source", "ingested_at"}


@pytest.mark.parametrize(("fn", "sql", "table", "model"), RATIOS)
def test_ratios_give_the_rows_of_the_table_oldest_first(fn, sql, table, model):
    order = "fiscal_year" if "fiscal_year" in model.model_fields else "date"
    annual = "AND period = 'annual'" if "period" in model.model_fields else ""  # quarterly rows come after 156
    rows = query(f"SELECT * FROM fundamentals.{table} WHERE ticker = 'AAPL' {annual} ORDER BY {order}")  # noqa: S608 - constants only
    served = sync._sync(fn)(" aapl ")
    stored = [k for k in model.model_fields if k not in _fxconv.ADDED]
    assert [r.model_dump(include=set(stored)) for r in served] == [{k: r[k] for k in stored} for r in rows]
    assert len(served) >= 10 and {r["source"] for r in rows} == {"fmp"}


@pytest.mark.parametrize(("fn", "table", "period", "amounts"), [
    (ratios.key_metrics, "key_metrics", "annual", ratios._AMOUNTS),
    (growth.owner_earnings, "owner_earnings", "quarterly", growth._AMOUNTS)])
def test_a_quote_gives_the_stored_amounts_times_the_rate_of_the_date(fn, table, period, amounts):
    # A CAD reporter from prod at run time and a USD reporter: each amount times forex(reported_currency, "EUR").
    (cad,) = query(f"SELECT ticker FROM fundamentals.{table} WHERE reported_currency = 'CAD' AND period = $1"  # noqa: S608 - constants only
                   " ORDER BY ticker LIMIT 1", period)
    for ticker in ("AAPL", cad["ticker"]):
        stored = sync._sync(fn)(ticker)
        with warnings.catch_warnings(record=True):  # an old row can have no rate: its amounts are None, checked below
            warnings.simplefilter("always")
            eur = sync._sync(fn)(ticker, quote=" eur ")
        days = [r.date for r in stored]
        rates = {c: {r.date: r.close for r in sync.forex(c, "EUR", min(days) - timedelta(days=14), max(days))}
                 for c in {r.reported_currency for r in stored} - {"EUR"}}
        assert len(eur) == len(stored) and sum(r.quote_date is not None for r in eur) > len(eur) / 2
        for s, e in zip(stored, eur, strict=True):
            rate = rates[s.reported_currency][e.quote_date] if e.quote_date else None
            want = {f: None if rate is None or getattr(s, f) is None else _fxconv.times(getattr(s, f), rate)
                    for f in amounts.money}
            if s.reported_currency == "EUR":
                want = {f: getattr(s, f) for f in amounts.money}
            assert e.model_dump() == {**s.model_dump(), **want, "quote": "EUR", "quote_date": e.quote_date}
            assert e.quote_date is None or timedelta(0) <= s.date - e.quote_date <= _fxconv.MAX_CARRY


@pytest.mark.parametrize(("table", "period"), [("key_metrics", "annual"), ("owner_earnings", "quarterly")])
def test_each_row_has_a_reported_currency(table, period):
    # The quote raises ValueError for a row with none. The tables are small (below 110,000 rows of each period).
    (got,) = query(f"SELECT count(*) AS n, count(reported_currency) AS known FROM fundamentals.{table}"  # noqa: S608 - constants only
                   " WHERE period = $1", period)
    assert got["n"] == got["known"] > Decimal(30000)
