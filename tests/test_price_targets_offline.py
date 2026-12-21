"""price_target_consensus() and price_target_summary(): the ticker check, the read of each table, the publishers list
and the synthetic data of the notebooks, with the database faked."""
import asyncio
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, price_targets

# The ticker and the publishers are prod labels. The values are made up.
FUNCTIONS = [(price_targets.price_target_consensus, price_targets._CONSENSUS_SQL, price_targets.PriceTargetConsensus,
              "price target consensus", "price_target_consensus"),
             (price_targets.price_target_summary, price_targets._SUMMARY_SQL, price_targets.PriceTargetSummary,
              "price target summary", "price_target_summary")]
IDS = ["consensus", "summary"]
SYNTHETIC = Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "estimates"


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        model = next(m for _, s, m, *_ in FUNCTIONS if s == sql)
        if args[0] != "AAPL":
            return []
        rows = [dict.fromkeys(model.model_fields) for _ in range(2)]
        for row, on in zip(rows, (date(2026, 12, 18), date(2026, 12, 19)), strict=True):
            row.update(ticker="AAPL", date=on)
            if "publishers" in row:
                row.update(publishers='["StreetInsider","Benzinga"]', last_month_avg_price_target=Decimal(0))
        if "publishers" in rows[0]:
            rows[0]["publishers"] = None
        return rows

    monkeypatch.setattr(price_targets, "_read", read)
    return reads


@pytest.mark.parametrize(("fn", "sql", "model", "kind", "table"), FUNCTIONS, ids=IDS)
def test_a_ticker_gives_its_rows_in_the_order_of_the_read(db, fn, sql, model, kind, table):
    found = asyncio.run(fn(" aapl "))
    assert [(type(r), r.ticker, r.date) for r in found] == [(model, "AAPL", date(2026, 12, 18)),
                                                             (model, "AAPL", date(2026, 12, 19))]
    assert db == [(sql, "AAPL")]


def test_the_publishers_text_becomes_a_list(db):
    found = asyncio.run(price_targets.price_target_summary("AAPL"))
    assert [r.publishers for r in found] == [None, ["StreetInsider", "Benzinga"]]
    assert found[1].last_month_avg_price_target == Decimal(0)


@pytest.mark.parametrize(("fn", "sql", "model", "kind", "table"), FUNCTIONS, ids=IDS)
@pytest.mark.parametrize(("ticker", "key"), [("MSFT", "MSFT"), ("brk.a", "BRK-A"), ("", None), (" ", None), (5, None)])
def test_a_ticker_with_no_rows_raises(db, fn, sql, model, kind, table, ticker, key):
    with pytest.raises(ValueError, match=f"^{re.escape(repr(ticker))} has no stored {kind}$"):
        asyncio.run(fn(ticker))
    assert db == ([(sql, key)] if key else [])


@pytest.mark.parametrize(("fn", "sql", "model", "kind", "table"), FUNCTIONS, ids=IDS)
def test_each_read_selects_the_model_fields_from_its_table_oldest_first(fn, sql, model, kind, table):
    assert sql == f"SELECT {', '.join(model.model_fields)} FROM estimates.{table} WHERE ticker = $1 ORDER BY date"  # noqa: S608 - the expected text


def test_the_synthetic_data_replaces_the_read_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    for obj, attr in [(_db, "_pool"), (price_targets, "_read")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(SYNTHETIC))
    import _synthetic_price_targets as synthetic  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    synthetic.use()
    consensus = asyncio.run(price_targets.price_target_consensus("aapl"))
    summary = asyncio.run(price_targets.price_target_summary("AAPL"))
    assert [r.date for r in consensus] == synthetic.DAYS == [r.date for r in summary]
    assert all(r.target_low and r.target_high and r.target_consensus is not None
               and r.target_low <= r.target_consensus <= r.target_high for r in consensus)
    assert all(r.publishers and set(r.publishers) <= set(synthetic.PUBLISHERS) for r in summary)
    assert all((r.last_month_count == 0) == (r.last_month_avg_price_target == 0) for r in summary)
    assert asyncio.run(price_targets.price_target_consensus("AAPL")) == consensus  # the same on every call
    assert asyncio.run(price_targets.price_target_consensus("MSFT")) != consensus
    with pytest.raises(ValueError, match="^'ZZZZ' has no stored price target summary$"):
        asyncio.run(price_targets.price_target_summary("ZZZZ"))
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(_db._pool())
