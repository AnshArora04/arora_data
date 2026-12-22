"""beneficial_ownership(): the ticker key, the date range, the SQL that the read sends and the synthetic switch, with the
database faked. The rows are made up: FMP data is not published."""
import asyncio
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _db, beneficial_ownership as bo, industry
from arora_data.dates import today_et

ROW = {"symbol": "ZZ-B", "cik": "0000000001", "cusip": "000000001", "filing_date": dt.date(2026, 4, 29),
       "accepted_date": dt.date(2026, 4, 29), "name_of_reporting_person": "Made-Up Advisers", "citizenship": "Delaware",
       "type_of_reporting_person": "IA", "sole_voting_power": 10, "shared_voting_power": 0,
       "sole_dispositive_power": 100, "shared_dispositive_power": 0, "amount_beneficially_owned": 100,
       "percent_of_class": Decimal("7.5"), "url": "https://example.com/13g"}
# A schedule about another issuer, under the same ticker.
OTHER = {**ROW, "cik": "0000000002", "cusip": "000000002", "name_of_reporting_person": "Made-Up Bank"}
CIKS = {"ZZ-B": "0000000001", "NOCIK": None}  # reference.company_profiles: NOCIK has a profile with no CIK


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if sql == bo._CIK_SQL:
            return [{"cik": CIKS[args[0]]}] if args[0] in CIKS else []
        return [dict(ROW), dict(OTHER)]

    monkeypatch.setattr(bo, "_read", read)
    return reads


def test_all_rows_with_own_only_false(db):
    got = asyncio.run(bo.beneficial_ownership(" zz.b ", dt.date(2026, 1, 1), dt.date(2026, 12, 1), own_only=False))
    assert [r.model_dump() for r in got] == [ROW, OTHER]
    assert db == [(bo._SQL, "ZZ-B", dt.date(2026, 1, 1), dt.date(2026, 12, 1))]


def test_the_default_keeps_the_reports_about_the_company_of_the_ticker(db):
    # Operator decision of 2026-12-20: own_only=True, by the CIK in reference.company_profiles.
    got = asyncio.run(bo.beneficial_ownership(" zz.b ", dt.date(2026, 1, 1), dt.date(2026, 12, 1)))
    assert [r.model_dump() for r in got] == [ROW]
    assert db == [(bo._CIK_SQL, "ZZ-B"), (bo._SQL, "ZZ-B", dt.date(2026, 1, 1), dt.date(2026, 12, 1))]


@pytest.mark.parametrize("ticker", ["NOCIK", "ZZZZ"])
def test_a_ticker_with_no_cik_raises_before_the_report_read_unless_own_only_is_false(db, ticker):
    with pytest.raises(ValueError, match=f"^{ticker} has no CIK in reference.company_profiles: give own_only=False"):
        asyncio.run(bo.beneficial_ownership(ticker))
    assert db == [(bo._CIK_SQL, ticker)]
    assert len(asyncio.run(bo.beneficial_ownership(ticker, own_only=False))) == 2


def test_defaults_are_all_history_until_today(db):
    asyncio.run(bo.beneficial_ownership("ZZ-B"))
    assert db[-1] == (bo._SQL, "ZZ-B", dt.date.min, today_et())


@pytest.mark.parametrize("ticker", ["", "  ", None, 5])
def test_blank_ticker_raises(db, ticker):
    with pytest.raises(ValueError, match=r"is not a ticker$"):
        asyncio.run(bo.beneficial_ownership(ticker))
    assert db == []


def test_start_after_end_raises(db):
    with pytest.raises(ValueError, match="start must be on or before end"):
        asyncio.run(bo.beneficial_ownership("AAPL", dt.date(2026, 2, 1), dt.date(2026, 1, 1)))
    assert db == []


def test_sql_reads_the_symbol_index_and_selects_each_field():
    select, rest = bo._SQL.split("  FROM ")
    assert rest == ("gov.beneficial_ownership\n WHERE symbol = $1 AND filing_date >= $2 AND filing_date <= $3\n"
                    " ORDER BY filing_date, name_of_reporting_person, cik, transaction_hash\n")
    assert [c.split()[-1] for c in select.removeprefix("\nSELECT ").split(",")] == list(bo.BeneficialOwnership.model_fields)


def test_synthetic_mode_serves_made_up_reports_and_blocks_the_database(monkeypatch, capsys):
    # use() patches these globally: setting each to itself first makes monkeypatch restore them afterwards.
    monkeypatch.setattr(_db, "_pool", _db._pool)
    monkeypatch.setattr(bo, "_read", bo._read)
    monkeypatch.delenv("ARORA_REAL_DATA", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "notebooks" / "unfinished" / "gov"))
    import _synthetic_beneficial_ownership as synthetic  # pyright: ignore[reportMissingImports] - on sys.path only at run time

    synthetic.use()
    assert capsys.readouterr().out == "Data: synthetic\n"
    got = asyncio.run(bo.beneficial_ownership("aapl", dt.date(2020, 1, 1), dt.date(2025, 12, 31)))
    assert got and {r.symbol for r in got} == {"AAPL"}
    assert all(dt.date(2020, 1, 1) <= r.filing_date <= dt.date(2025, 12, 31) for r in got)
    assert [r.filing_date for r in got] == sorted(r.filing_date for r in got)
    jpm = asyncio.run(bo.beneficial_ownership("JPM", own_only=False))
    assert len({r.cik for r in jpm}) > 1  # schedules about other issuers
    assert {r.cik for r in asyncio.run(bo.beneficial_ownership("JPM"))} == {synthetic._CIKS["JPM"]}  # the default
    with pytest.raises(RuntimeError, match="synthetic data has no database"):
        asyncio.run(industry.industry("AAPL"))  # a read that the helper does not replace must not reach prod
