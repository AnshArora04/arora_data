"""sector_pe() and sector_performance(): the SQL and its arguments, the sector and exchange names, the default end and
the row mapping, with the database faked."""
import asyncio
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import sector

START, END = date(2026, 1, 5), date(2026, 1, 6)
# Made-up rows in the shape of the tables.
PE = [{"sector": "Technology", "exchange": "AMEX", "date": START, "pe": None},
      {"sector": "Technology", "exchange": "NASDAQ", "date": START, "pe": Decimal("30.5")}]
PERFORMANCE = [{"sector": "Technology", "exchange": "NYSE", "date": START, "average_change": Decimal("-1.25")}]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        return {sector._PE_SQL: PE, sector._PERFORMANCE_SQL: PERFORMANCE}[sql]

    monkeypatch.setattr(sector, "_read", read)
    return reads


def test_sector_pe_gives_the_stored_rows(db):
    got = asyncio.run(sector.sector_pe("Technology", START, END))
    assert [r.model_dump() for r in got] == PE
    assert db == [(sector._PE_SQL, "Technology", START, END, None)]


def test_sector_performance_gives_the_stored_rows(db):
    got = asyncio.run(sector.sector_performance("Technology", START, END, "nyse"))
    assert [r.model_dump() for r in got] == PERFORMANCE
    assert db == [(sector._PERFORMANCE_SQL, "Technology", START, END, "NYSE")]


def test_sector_and_exchange_names_in_any_case_and_spacing(db):
    asyncio.run(sector.sector_pe("  real   ESTATE ", START, END, " Nasdaq "))
    assert db == [(sector._PE_SQL, "Real Estate", START, END, "NASDAQ")]


def test_default_end_is_today_in_eastern_time(db, monkeypatch):
    monkeypatch.setattr(sector, "today_et", lambda: date(2026, 2, 1))
    asyncio.run(sector.sector_performance("Energy", START))
    assert db == [(sector._PERFORMANCE_SQL, "Energy", START, date(2026, 2, 1), None)]


def test_sql_reads_one_sector_in_the_range_by_date_then_exchange():
    assert "SELECT sector, exchange, date, pe\n  FROM market.sector_pe_history\n" in sector._PE_SQL
    assert "average_change\n  FROM market.sector_performance_history\n" in sector._PERFORMANCE_SQL
    for sql in (sector._PE_SQL, sector._PERFORMANCE_SQL):
        assert "WHERE sector = $1 AND date >= $2 AND date <= $3 AND ($4::text IS NULL OR exchange = $4)" in sql
        assert sql.rstrip().endswith("ORDER BY date, exchange")


@pytest.mark.parametrize("name", ["Tech", "", None, "Information Technology"])
def test_another_sector_raises_before_any_read(db, name):
    with pytest.raises(ValueError, match=r"is not a sector: use one of Basic Materials, .*, Utilities$"):
        asyncio.run(sector.sector_pe(name, START, END))
    assert db == []


@pytest.mark.parametrize("name", ["LSE", "", "ALL"])
def test_another_exchange_raises_before_any_read(db, name):
    with pytest.raises(ValueError, match=r"is not an exchange: use one of AMEX, NASDAQ, NYSE, or None for all$"):
        asyncio.run(sector.sector_performance("Energy", START, END, name))
    assert db == []


def test_start_after_end_raises_before_any_read(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        asyncio.run(sector.sector_pe("Energy", END, START))
    assert db == []


def test_synthetic_sector_replaces_the_sector_reads_and_blocks_the_database(monkeypatch):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    from arora_data import _db, fred
    for obj, attr in [(_db, "_pool"), (sector, "_read")]:
        monkeypatch.setattr(obj, attr, getattr(obj, attr))
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "market"))
    import _synthetic_sector  # pyright: ignore[reportMissingImports] (on sys.path at run time)

    _synthetic_sector.use()
    pe = asyncio.run(sector.sector_pe("technology", date(2026, 1, 1), date(2026, 1, 9)))
    assert [(r.date, r.exchange) for r in pe[:3]] == [(date(2026, 1, 1), e) for e in sector.EXCHANGES]
    assert len(pe) == 7 * 3 and all(r.sector == "Technology" for r in pe)  # 7 weekdays, 3 exchanges
    assert {r.exchange for r in asyncio.run(sector.sector_pe("Energy", START, END, "NYSE"))} == {"NYSE"}
    change = asyncio.run(sector.sector_performance("Energy", START, END))
    assert len(change) == 6 and all(-50 <= (r.average_change or 0) <= 50 for r in change)
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(fred.fred("DFF", date(2026, 1, 1)))  # a read it does not replace must not reach prod
