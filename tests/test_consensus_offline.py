"""consensus_estimates() and earnings_surprises(): the ticker check, the read of each table and the synthetic data of
the notebook, with the database faked."""
import asyncio
import re
import warnings
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, consensus
from arora_data.dates import today_et

# The ticker is a prod label. The rows are made up.
SYNTHETIC = Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "estimates"
READ = datetime(2026, 12, 19, 5, 12, tzinfo=UTC)


@pytest.fixture
def db(monkeypatch):
    reads = []
    monkeypatch.setattr(consensus, "today_et", lambda now=None: today_et(now) if now else date(2026, 12, 30))

    async def read(sql, *args):
        reads.append((sql, *args))
        if args[0] != "AAPL":
            return []
        if sql == consensus._ESTIMATES_SQL:
            return [{"ticker": "AAPL", "fiscal_year": y, "fiscal_quarter": 0, "estimate_date": date(y, 6, 30),
                     "revenue_estimate": Decimal("1.0E11"), "ebitda_estimate": None, "eps_estimate": Decimal("1.23"),
                     "analyst_count": 9, "ingested_at": READ, "revenue": None} for y in (2026, 2027)]
        return [{"ticker": "AAPL", "date": d, "eps_estimated": Decimal("0.50"), "eps_actual": actual,
                 "revenue_estimated": None, "revenue_actual": None}
                for d, actual in ((date(2026, 8, 3), Decimal("0.55")), (date(2027, 2, 1), None))]

    monkeypatch.setattr(consensus, "_read", read)
    return reads


def test_the_estimates_are_one_row_for_each_fiscal_year_in_the_order_of_the_read(db):
    found = asyncio.run(consensus.consensus_estimates(" aapl "))
    assert [(r.fiscal_year, r.estimate_date, r.eps_estimate, r.ingested_at) for r in found] == [
        (2026, date(2026, 6, 30), Decimal("1.23"), READ), (2027, date(2027, 6, 30), Decimal("1.23"), READ)]
    assert db == [(consensus._ESTIMATES_SQL, "AAPL")]


def estimates(monkeypatch, *years):
    """The rows and the warnings of a made-up ticker. years: (fiscal_year, estimate, revenue, analysts, read)."""
    async def read(_sql, _ticker):
        return [{"ticker": "ZZA", "fiscal_year": y, "fiscal_quarter": 0, "estimate_date": date(y, 12, 31),
                 "revenue_estimate": Decimal(e), "ebitda_estimate": Decimal(e), "eps_estimate": Decimal(e),
                 "analyst_count": n, "ingested_at": day, "revenue": r and Decimal(r)} for y, e, r, n, day in years]

    async def caller():
        return await consensus.consensus_estimates("zza")

    monkeypatch.setattr(consensus, "_read", read)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        found = asyncio.run(caller())
    assert {w.filename for w in caught} <= {__file__}
    return found, [str(w.message) for w in caught]


@pytest.mark.parametrize(("analysts", "shown"), [(0, None), (1, 7), (None, 7)])
def test_with_0_analysts_of_the_revenue_only_the_revenue_is_none(db, monkeypatch, analysts, shown):
    (row,), texts = estimates(monkeypatch, (2025, 7, 100, analysts, READ))
    assert (row.revenue_estimate, row.ebitda_estimate, row.eps_estimate) == (shown, 7, 7)
    assert row.analyst_count == analysts and bool(texts) == bool(shown)  # an estimate of 0 analysts is not compared


@pytest.mark.parametrize(("analysts", "shown"), [(0, (None, None, 0)), (1, (0, 0, 0))])
def test_with_0_analysts_an_ebitda_of_0_is_none_too(db, monkeypatch, analysts, shown):
    (row,), _ = estimates(monkeypatch, (2025, 0, 100, analysts, READ))
    assert (row.revenue_estimate, row.ebitda_estimate, row.eps_estimate) == shown


def test_a_future_year_of_an_old_read_gives_a_warning(db, monkeypatch):
    # 30 days before 2026-12-30 is 2026-11-30, in Eastern time: 04:59 UTC is still the day before.
    old, new = datetime(2026, 11, 30, 4, 59, tzinfo=UTC), datetime(2026, 11, 30, 5, 0, tzinfo=UTC)
    found, texts = estimates(monkeypatch, (2025, 7, None, 3, old), (2026, 7, None, 3, old), (2027, 7, None, 3, new),
                             (2028, 7, None, 3, old))
    assert texts == ["ZZA: the last read of the fiscal years 2026, 2028 is more than 30 days old (ingested_at)"]
    assert [r.revenue_estimate for r in found] == [7] * 4


def test_a_fiscal_year_that_ends_today_is_not_a_future_year(db, monkeypatch):
    monkeypatch.setattr(consensus, "today_et", lambda now=None: today_et(now) if now else date(2026, 12, 31))
    assert estimates(monkeypatch, (2026, 7, None, 3, datetime(2026, 1, 5, tzinfo=UTC)))[1] == []


@pytest.mark.parametrize(("values", "text"), [
    ((200,), None), (("200.1",), ("2.0", 1)), ((50,), None),
    (("49.9",), ("0.50", 1)), ((100, 100, 900), None),
    ((100, 730, 900), ("7.3", 3)), ((0, 0, 100), None),
    ((123456,), ("1200", 1)), (("0.0067",), ("0.000067", 1))])
def test_past_estimates_far_from_the_revenue_give_a_warning(db, monkeypatch, values, text):
    years = [(2020 + i, v, 100, 3, READ) for i, v in enumerate(values)]
    found, texts = estimates(monkeypatch, *years, (2027, 99999, None, 3, READ))
    assert texts == ([] if text is None else [
        f"ZZA: the past revenue estimates are typically {text[0]} times the revenue (years compared: {text[1]})."
        " They can be in another currency or unit, or of another kind of revenue"])
    assert found[0].revenue_estimate == Decimal(values[0])


def test_the_surprises_keep_a_future_report_with_no_actual_values(db):
    found = asyncio.run(consensus.earnings_surprises("AAPL"))
    assert [(r.date, r.eps_actual) for r in found] == [(date(2026, 8, 3), Decimal("0.55")), (date(2027, 2, 1), None)]
    assert db == [(consensus._SURPRISES_SQL, "AAPL")]


@pytest.mark.parametrize(("call", "sql", "kind"), [
    (consensus.consensus_estimates, consensus._ESTIMATES_SQL, "consensus estimates"),
    (consensus.earnings_surprises, consensus._SURPRISES_SQL, "earnings surprises")], ids=["estimates", "surprises"])
@pytest.mark.parametrize(("ticker", "key"), [("MSFT", "MSFT"), ("brk.a", "BRK-A"), ("", None), (" ", None), (5, None)])
def test_a_ticker_with_no_rows_raises(db, call, sql, kind, ticker, key):
    with pytest.raises(ValueError, match=f"^{re.escape(repr(ticker))} has no stored {kind}$"):
        asyncio.run(call(ticker))
    assert db == ([(sql, key)] if key else [])


def test_the_estimates_read_keeps_the_newest_read_of_each_fiscal_year():
    assert " ".join(consensus._ESTIMATES_SQL.split()) == (
        "SELECT DISTINCT ON (e.fiscal_year) e.ticker, e.fiscal_year, e.fiscal_quarter,"
        " e.estimate_date, e.revenue_estimate, e.ebitda_estimate, e.eps_estimate, e.analyst_count, e.ingested_at,"
        " i.revenue FROM estimates.consensus_estimates e LEFT JOIN fundamentals.income_statements i"
        " ON i.ticker = e.ticker AND i.period = 'annual' AND i.revenue > 0"
        " AND i.period_end_date BETWEEN e.estimate_date - 45 AND e.estimate_date + 45 WHERE e.ticker = $1"
        " AND e.fiscal_quarter = 0"
        " ORDER BY e.fiscal_year, e.ingested_at DESC, e.estimate_date DESC,"
        " abs(i.period_end_date - e.estimate_date)")


def test_the_surprises_read_gives_every_row_of_the_ticker_oldest_first():
    assert " ".join(consensus._SURPRISES_SQL.split()) == (
        "SELECT ticker, date, eps_estimated, eps_actual, revenue_estimated, revenue_actual"
        " FROM estimates.earnings_surprises WHERE ticker = $1 ORDER BY date")


def test_the_synthetic_data_replaces_the_read_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    for obj, attr in [(_db, "_pool"), (consensus, "_read")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.setattr(consensus, "today_et", lambda now=None: date(2030, 1, 1))  # use() must set its own day
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(SYNTHETIC))
    import _synthetic_consensus as synthetic  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    synthetic.use()
    assert consensus.today_et() == date(2026, 12, 30)  # else the made-up reads get old, and each call warns
    estimates = asyncio.run(consensus.consensus_estimates("aapl"))
    surprises = asyncio.run(consensus.earnings_surprises("AAPL"))
    assert [r.fiscal_year for r in estimates] == list(range(2020, 2031))
    assert all(r.eps_estimate and r.analyst_count for r in estimates)
    assert [r.date for r in surprises] == sorted(r.date for r in surprises) and len(surprises) == 24
    assert [r.eps_actual is None for r in surprises] == [False] * 22 + [True] * 2  # the last 2 are future reports
    assert asyncio.run(consensus.consensus_estimates("AAPL")) == estimates  # the same on every call
    assert asyncio.run(consensus.consensus_estimates("MSFT")) != estimates
    with pytest.warns(UserWarning) as caught:  # the made-up ticker with each case of the rules
        cases = asyncio.run(consensus.consensus_estimates("ZZA"))
    assert [str(w.message).split(": ")[1] for w in caught] == [
        "the last read of the fiscal years 2030 is more than 30 days old (ingested_at)",
        "the past revenue estimates are typically 5 times the revenue (years compared"]
    assert [r.fiscal_year for r in cases if r.revenue_estimate is None] == [2020]
    assert cases[0].ebitda_estimate is None and cases[0].eps_estimate
    with pytest.raises(ValueError, match="^'ZZZZ' has no stored earnings surprises$"):
        asyncio.run(consensus.earnings_surprises("ZZZZ"))
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(_db._pool())
