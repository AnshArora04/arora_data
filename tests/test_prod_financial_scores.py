"""Read-only checks of financial_scores() against prod. Skipped when there is no .env. The asserts print no FMP
values."""
import datetime as dt

import pytest

from arora_data import _db, financial_scores, sync

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def test_financial_scores_is_the_rows_of_the_table():
    start, end = dt.date(2026, 6, 1), dt.date(2026, 12, 19)
    got = sync._sync(financial_scores.financial_scores)("aapl", start, end)
    rows = query("SELECT date, altman_z_score, piotroski_score, revenue FROM reference.financial_scores"
                 " WHERE ticker = 'AAPL' AND date BETWEEN $1 AND $2 ORDER BY date", start, end)
    assert got and [(r.date, r.altman_z_score, r.piotroski_score, r.revenue) for r in got] == [tuple(r) for r in rows]


def test_unknown_ticker_raises():
    with pytest.raises(ValueError, match="is not a ticker"):
        sync._sync(financial_scores.financial_scores)("NOT-A-TICKER")


def test_reported_currency_is_the_stored_one_or_none():
    # The main repo stores the currency since 2026-12-22. The other rows can have none: the test accepts both.
    ticker = query("SELECT ticker FROM reference.financial_scores WHERE reported_currency IS NOT NULL"
                   " ORDER BY date, ticker LIMIT 1")[0]["ticker"]
    rows = query("SELECT date, reported_currency FROM reference.financial_scores WHERE ticker = $1 ORDER BY date", ticker)
    got = [(r.date, r.reported_currency) for r in sync._sync(financial_scores.financial_scores)(ticker)]
    assert got == [tuple(r) for r in rows] and any(currency for _, currency in got)


@pytest.mark.parametrize("sql", [financial_scores._SCORES_SQL.replace("$2", "'2026-01-01'").replace("$3", "'2026-12-31'"),
                                 financial_scores._KNOWN_SQL])
def test_reads_use_the_ticker_index(sql):
    plan = "\n".join(r[0] for r in query("EXPLAIN " + sql.replace("$1", "'AAPL'")))
    assert "Index" in plan and "Seq Scan" not in plan, plan
