"""usa_fmp_insider_trades(): the ticker key, the date range, the SQL that the read sends and the synthetic switch, with the
database faked. The rows are made up: FMP data is not published."""
import asyncio
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, fmp_insider as fi, usa_industry
from arora_data.dates import today_et

ROW = {"symbol": "ZZ-B", "transaction_date": dt.date(2026, 3, 2), "filing_date": dt.date(2026, 3, 4), "form_type": "4",
       "company_cik": "0000000001", "reporting_cik": "0000000002", "reporting_name": "Person A",
       "type_of_owner": "director", "transaction_type": "S-Sale", "acquisition_or_disposition": "D",
       "direct_or_indirect": "D", "security_name": "Common Stock", "securities_transacted": 100,
       "price": Decimal("50.00"), "securities_owned": 1000, "url": "https://example.com/4"}


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        return [dict(ROW)]

    monkeypatch.setattr(fi, "_read", read)
    return reads


def test_read(db):
    got = asyncio.run(fi.usa_fmp_insider_trades(" zz.b ", dt.date(2026, 1, 1), dt.date(2026, 12, 1)))
    assert [r.model_dump() for r in got] == [ROW]
    assert db == [(fi._SQL, "ZZ-B", dt.date(2026, 1, 1), dt.date(2026, 12, 1))]


def test_defaults_are_all_history_until_today(db):
    asyncio.run(fi.usa_fmp_insider_trades("AAPL"))
    assert db == [(fi._SQL, "AAPL", dt.date.min, today_et())]


@pytest.mark.parametrize("ticker", ["", "  ", None, 5])
def test_blank_ticker_raises(db, ticker):
    with pytest.raises(ValueError, match=r"is not a ticker$"):
        asyncio.run(fi.usa_fmp_insider_trades(ticker))
    assert db == []


def test_start_after_end_raises(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        asyncio.run(fi.usa_fmp_insider_trades("AAPL", dt.date(2026, 2, 1), dt.date(2026, 1, 1)))
    assert db == []


def test_sql_reads_the_symbol_index_and_selects_each_field():
    select, rest = fi._SQL.split("  FROM ")
    assert rest == ("gov.insider_trades\n WHERE symbol = $1 AND transaction_date >= $2 AND transaction_date <= $3\n"
                    " ORDER BY transaction_date, filing_date, reporting_cik, url, security_name, transaction_hash\n")
    assert [c.split()[-1] for c in select.removeprefix("\nSELECT ").split(",")] == list(fi.FmpInsiderTrade.model_fields)


def test_synthetic_mode_serves_made_up_trades_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(fi, "_read", fi._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "gov"))
    import _synthetic_fmp_insider as synthetic  # pyright: ignore[reportMissingImports] - on sys.path only at run time

    synthetic.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(fi.usa_fmp_insider_trades("aapl", dt.date(2025, 1, 1), dt.date(2025, 12, 31)))
    assert got and {r.symbol for r in got} == {"AAPL"}
    assert all(dt.date(2025, 1, 1) <= r.transaction_date <= dt.date(2025, 12, 31) for r in got)
    assert [r.transaction_date for r in got] == sorted(r.transaction_date for r in got)
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(usa_industry.usa_industry("AAPL"))  # a read that the helper does not replace must not reach prod
