"""index_constituents(): the index name key, the unknown index, the required date, the row fields and the SQL, with the database faked. The rows are made up: FMP data is not published."""
import asyncio
import importlib
import datetime as dt
from pathlib import Path
from typing import Any

import pytest

from arora_data import _db, usa_industry, index_constituents


def selected(sql):
    """The output names of the SELECT list of sql."""
    select = sql.split("  FROM ")[0].removeprefix("\nSELECT ")
    return [c.split()[-1] for c in select.replace("\n", " ").split(",")]

NAMES = [{"index_name": "dowjones"}, {"index_name": "nasdaq"}, {"index_name": "sp500"}]
ROW = {"index_name": "sp500", "ticker": "ZZTA", "security_name": "Made-Up Alpha", "effective_date": dt.date(2001, 2, 3),
       "removal_date": None, "sector": "Technology", "sub_sector": "Software", "headquarters": "Springfield",
       "cik": "0000000001", "founded": "1970", "reason": None}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if sql == index_constituents._NAMES_SQL:
            return [dict(r) for r in NAMES]
        assert sql == index_constituents._MEMBERS_SQL
        return [dict(ROW)]

    monkeypatch.setattr(index_constituents, "_read", read)
    return reads


def test_members_on_a_date(db):
    got = asyncio.run(index_constituents.index_constituents("sp500", dt.date(2020, 1, 2)))
    assert [r.model_dump() for r in got] == [ROW]
    assert db == [(index_constituents._NAMES_SQL,), (index_constituents._MEMBERS_SQL, "sp500", dt.date(2020, 1, 2))]


def test_index_name_key(db):
    asyncio.run(index_constituents.index_constituents(" NASDAQ ", dt.date(2026, 12, 18)))
    assert db[-1] == (index_constituents._MEMBERS_SQL, "nasdaq", dt.date(2026, 12, 18))


def test_a_call_with_no_date_fails(db):
    call: Any = index_constituents.index_constituents  # Any: the type checker refuses the call too
    with pytest.raises(TypeError, match="missing 1 required positional argument: 'date'"):
        call("sp500")
    assert db == []


@pytest.mark.parametrize("on", [None, "2020-01-02", 2020, ""])
def test_a_date_that_is_not_a_date_raises_before_the_read(db, on):
    with pytest.raises(ValueError, match=r"^date .*: give a date, for example datetime\.date\(2020, 1, 2\)$"):
        asyncio.run(index_constituents.index_constituents("sp500", on))
    assert db == []


@pytest.mark.parametrize("name", ["ndx", "", None, 5])
def test_unknown_index_raises_with_the_stored_names(db, name):
    with pytest.raises(ValueError, match=r"is not a stored index: use one of dowjones, nasdaq, sp500$"):
        asyncio.run(index_constituents.index_constituents(name, dt.date(2020, 1, 2)))
    assert db == [(index_constituents._NAMES_SQL,)]


def test_sql_is_the_membership_rule_and_selects_each_field_of_the_row():
    assert index_constituents._MEMBERS_SQL.endswith(
        "  FROM reference.index_constituents\n"
        " WHERE index_name = $1 AND effective_date <= $2 AND (removal_date IS NULL OR removal_date > $2)\n"
        " ORDER BY ticker, effective_date\n")
    assert selected(index_constituents._MEMBERS_SQL) == list(index_constituents.IndexConstituent.model_fields)
    assert index_constituents._NAMES_SQL == ("SELECT DISTINCT index_name FROM reference.index_constituents "
                                             "ORDER BY index_name")


def test_synthetic_mode_serves_made_up_rows_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(index_constituents, "_read", index_constituents._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "reference"))
    synthetic = importlib.import_module("_synthetic_index_constituents")  # the notebook folder is not a package

    synthetic.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    on = dt.date(2026, 12, 19)
    got = asyncio.run(index_constituents.index_constituents("SP500", on))
    assert got and all(r.effective_date <= on and (r.removal_date is None or r.removal_date > on) for r in got)
    assert [r.ticker for r in got] == sorted(r.ticker for r in got)
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
