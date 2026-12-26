"""Read-only checks of statements.py against prod: the index of each read and the rows of the table. Skipped when there is no
login."""
import warnings
from datetime import date, timedelta

import pytest

from arora_data import _db, _fxconv, statements, sync

pytestmark = pytest.mark.skipif(not _db._found_dsn(), reason="no login")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


# statements: each read uses the unique index that starts with (ticker, period). A ticker has 166 rows at most (2026-12-26).
STATEMENTS = [(statements.income_statements, statements._INCOME_SQL, "income_statements", statements.IncomeStatement),
              (statements.balance_sheets, statements._BALANCE_SQL, "balance_sheets", statements.BalanceSheet),
              (statements.cash_flow_statements, statements._CASH_FLOW_SQL, "cash_flow_statements",
               statements.CashFlowStatement)]


@pytest.mark.parametrize(("fn", "sql", "table", "model"), STATEMENTS)
def test_statements_read_the_index_and_give_every_column_but_the_load_columns(fn, sql, table, model):
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {sql}", "AAPL", "quarterly"))
    assert f"{table}_ticker_period_" in plan and "Seq Scan" not in plan, plan
    columns = query("SELECT column_name::text AS c FROM information_schema.columns"
                    " WHERE table_schema = 'fundamentals' AND table_name = $1", table)
    assert {r["c"] for r in columns} - set(model.model_fields) == {"id", "source", "ingested_at"}


@pytest.mark.parametrize(("fn", "sql", "table", "model"), STATEMENTS)
def test_statements_give_the_rows_of_the_table_oldest_first(fn, sql, table, model):
    rows = query(f"SELECT * FROM fundamentals.{table} WHERE ticker = 'AAPL' AND period = 'quarterly'"  # noqa: S608 - a constant table
                 " ORDER BY period_end_date, fiscal_year, fiscal_quarter")
    served = sync._sync(fn)(" aapl ", "quarterly")
    stored = [k for k in model.model_fields if k not in _fxconv.ADDED]
    assert [r.model_dump() for r in served] == [{**{k: r[k] for k in stored}, "quote": None, "quote_date": None}
                                                for r in rows]
    assert len(served) >= 40 and {r["source"] for r in rows} == {"fmp"}
    annual = sync._sync(fn)("AAPL")
    assert {r.period for r in annual} == {"annual"} and len(annual) >= 10


@pytest.mark.parametrize(("fn", "sql", "table", "model"), STATEMENTS)
def test_statements_in_a_quote_are_the_stored_amounts_times_the_period_end_rate(fn, sql, table, model):
    # A CAD reporter and a USD reporter (integration wave 2): every amount times forex(reported_currency, "EUR").
    (cad,) = query(f"SELECT ticker FROM fundamentals.{table} WHERE reported_currency = 'CAD' AND period = 'annual'"  # noqa: S608 - a constant table
                   " ORDER BY ticker LIMIT 1")
    money = [f for f, i in model.model_fields.items() if i.annotation == statements.Decimal | None
             and f not in statements._SHARES]
    for ticker in ("AAPL", cad["ticker"]):
        stored = sync._sync(fn)(ticker)
        with warnings.catch_warnings(record=True):  # a row before the first rate: checked below
            warnings.simplefilter("always")
            eur = sync._sync(fn)(ticker, quote="eur")
        start, end = stored[0].period_end_date - timedelta(days=14), stored[-1].period_end_date
        rates = {c: {r.date: r.close for r in sync.forex(c, "EUR", start, end) if r.close is not None}
                 for c in {r.reported_currency for r in stored} - {"EUR"}}  # a company can change its currency
        # The first rate of EUR is of January 1999: a forex() that loses its early rates fails here.
        assert all(min(days) <= max(start + timedelta(days=7), date(1999, 1, 31)) for days in rates.values()), ticker
        assert len(eur) == len(stored) and {r.quote for r in eur} == {"EUR"}
        for s, e in zip(stored, eur, strict=True):
            if s.reported_currency == "EUR":  # already in quote
                assert e.quote_date is None and all(getattr(e, f) == getattr(s, f) for f in money)
                continue
            if s.period_end_date < min(rates[s.reported_currency]):  # before the first rate, for example EURUSD in 1999
                assert e.quote_date is None and all(getattr(e, f) is None for f in money), (ticker, s.period_end_date)
                continue
            # Each other row has the rate of the latest day on or before its period end.
            assert e.quote_date == max(d for d in rates[s.reported_currency] if d <= s.period_end_date), ticker
            assert s.period_end_date - e.quote_date <= _fxconv.MAX_CARRY
            rate = rates[s.reported_currency][e.quote_date]
            times = _fxconv.times
            assert all(getattr(e, f) == (None if getattr(s, f) is None else times(getattr(s, f), rate))
                       for f in money), (ticker, s.period_end_date)
            assert all(getattr(e, f) == getattr(s, f) for f in statements._SHARES & set(model.model_fields))
