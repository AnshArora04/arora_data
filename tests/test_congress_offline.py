"""usa_congress_trades(): the chamber, the ticker forms, the date range, the SQL that each read sends and the synthetic
switch, with the database faked. The rows are made up: FMP data is not published."""
import asyncio
import datetime as dt
from pathlib import Path

import pytest

from arora_data import _db, congress, usa_industry
from arora_data.dates import today_et

ROW = {"symbol": "ZZTA", "member_id": "Z000001", "first_name": "A.", "last_name": "Person", "office": "Person, A.",
       "district": "IL", "transaction_date": dt.date(2026, 11, 9), "disclosure_date": dt.date(2026, 11, 25),
       "owner": "Self", "asset_description": "Made-Up Alpha Inc.", "asset_type": "Stock",
       "transaction_type": "Purchase", "amount": "$1,001 - $15,000", "capital_gains_over_200": None, "comment": None,
       "link": "https://example.com/ptr/1"}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        return [dict(ROW)]

    monkeypatch.setattr(congress, "_read", read)
    return reads


def test_ticker_read(db):
    got = asyncio.run(congress.usa_congress_trades("senate", " zzta ", dt.date(2026, 1, 1), dt.date(2026, 12, 1)))
    assert [t.model_dump() for t in got] == [ROW]
    assert db == [(congress._TICKER_SQL["senate"], ["ZZTA"], dt.date(2026, 1, 1), dt.date(2026, 12, 1))]


@pytest.mark.parametrize("ticker", ["brk.b", "BRK-B", "brk/b"])
def test_a_share_class_matches_its_3_forms(db, ticker):
    asyncio.run(congress.usa_congress_trades("house", ticker))
    assert db[0][1] == ["BRK-B", "BRK.B", "BRK/B"]


def test_range_read_defaults_to_all_history_until_today(db):
    asyncio.run(congress.usa_congress_trades("house"))
    assert db == [(congress._RANGE_SQL["house"], dt.date.min, today_et())]


@pytest.mark.parametrize("chamber", ["Senate", "both", None])
def test_unknown_chamber_raises(db, chamber):
    with pytest.raises(ValueError, match=r"^chamber must be one of senate, house, not "):
        asyncio.run(congress.usa_congress_trades(chamber))
    assert db == []


@pytest.mark.parametrize("ticker", ["", "  ", 5])
def test_blank_ticker_raises(db, ticker):
    with pytest.raises(ValueError, match=r"is not a ticker$"):
        asyncio.run(congress.usa_congress_trades("senate", ticker))
    assert db == []


def test_start_after_end_raises(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        asyncio.run(congress.usa_congress_trades("senate", None, dt.date(2026, 2, 1), dt.date(2026, 1, 1)))
    assert db == []


@pytest.mark.parametrize(("chamber", "table", "member_id"), [("senate", "gov.senate_trading", "senate_id"),
                                                            ("house", "gov.house_trading", "member_id")])
def test_sql_reads_the_chambers_table(chamber, table, member_id):
    for sql in (congress._TICKER_SQL[chamber], congress._RANGE_SQL[chamber]):
        select, rest = sql.split("  FROM ")
        assert rest.startswith(f"{table}\n WHERE ")
        assert [c.split()[-1] for c in select.removeprefix("\nSELECT ").split(",")] == list(congress.CongressTrade.model_fields)
        assert f"{member_id} AS member_id" in select
        assert "transaction_date >= $" in rest and rest.endswith(
            "\n ORDER BY transaction_date, last_name, first_name, symbol, asset_description, transaction_hash\n")
    assert " WHERE symbol = ANY($1) AND transaction_date >= $2 AND transaction_date <= $3\n" in congress._TICKER_SQL[chamber]
    assert " WHERE transaction_date >= $1 AND transaction_date <= $2\n" in congress._RANGE_SQL[chamber]


def test_synthetic_mode_serves_made_up_trades_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(congress, "_read", congress._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "gov"))
    import _synthetic_congress  # pyright: ignore[reportMissingImports] - on sys.path only at run time

    _synthetic_congress.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    senate = asyncio.run(congress.usa_congress_trades("senate", None, dt.date(2026, 1, 1), dt.date(2026, 6, 30)))
    assert senate and all(dt.date(2026, 1, 1) <= t.transaction_date <= dt.date(2026, 6, 30) for t in senate)
    assert [t.transaction_date for t in senate] == sorted(t.transaction_date for t in senate)
    nvda = asyncio.run(congress.usa_congress_trades("house", "nvda"))
    assert nvda and {t.symbol for t in nvda} == {"NVDA"}
    assert {t.symbol for t in asyncio.run(congress.usa_congress_trades("house", "BRK-B"))} == {"BRK-B", "BRK/B"}
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
