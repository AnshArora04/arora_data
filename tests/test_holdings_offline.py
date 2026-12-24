"""usa_fund_holdings(), usa_etf_holdings() and their series: the symbol lookup, the latest report on or before a date and its
default, with the database faked."""
import asyncio
import re
from datetime import date
from decimal import Decimal

import pytest

from arora_data import holdings

# The symbols are prod labels of 2026-12-05. The reports and the holdings are made up.
TODAY = date(2026, 12, 5)
D1, D2 = date(2026, 3, 31), date(2026, 6, 30)
REPORTS = {holdings._FUND_REPORT_SQL: {"VWITX": [D1, D2]}, holdings._ETF_REPORT_SQL: {"AGG": [D1, D2]}}


def fund_row(line_no, on):
    return {"fund_symbol": "VWITX", "cik": "0000225997", "report_date": on, "line_no": line_no,
            "holding_symbol": None, "asset_from": None, "holding_name": f"bond {line_no}", "title": None,
            "cusip": "57585BSJ8", "isin": None, "other_id": None, "other_id_type": None,
            "balance": Decimal("1315000.0000"), "units": "PA", "currency": "USD", "value_usd": Decimal("1442808.27"),
            "pct_value": Decimal("0.0100"), "asset_category": "DBT", "issuer_category": "MUN", "inv_country": "US",
            "payoff_profile": "Long"}


def etf_row(line_no, on):
    return {"symbol": "AGG", "as_of_date": on, "filed_date": date(2026, 8, 25), "accession": "0001410368-26-000001",
            "form_type": "NPORT-P", "line_no": line_no, "asset": "AAPL", "asset_from": "cusip_map", "name": "APPLE",
            "security_cusip": "037833100", "isin": None, "other_id": None, "other_id_type": None,
            "balance": Decimal(10), "units": "NS", "shares_number": 10, "weight_percentage": Decimal("0.5"),
            "market_value": Decimal("2000.10"), "asset_category": "EC", "payoff_profile": "Long"}


SERIES = [{"symbol": "AGG", "reports": 2, "first_date": D1, "latest_date": D2}]


@pytest.fixture
def db(monkeypatch):
    reads = []

    async def read(sql, *args):
        reads.append((sql, *args))
        if sql in REPORTS:
            symbol, on = args
            dates = REPORTS[sql].get(symbol)
            return [{"found": dates is not None, "report_date": max((d for d in dates or () if d <= on), default=None)}]
        if sql == holdings._FUND_HOLDINGS_SQL:
            return [fund_row(n, args[1]) for n in (1, 2)]
        if sql == holdings._ETF_HOLDINGS_SQL:
            return [etf_row(n, args[1]) for n in (1, 2)]
        return [dict(s) for s in SERIES]

    monkeypatch.setattr(holdings, "_read", read)
    monkeypatch.setattr(holdings, "today_et", lambda: TODAY)
    return reads


def test_fund_holdings_default_to_the_latest_report_up_to_today(db):
    found = asyncio.run(holdings.usa_fund_holdings(" vwitx "))
    assert [(h.fund_symbol, h.report_date, h.line_no) for h in found] == [("VWITX", D2, 1), ("VWITX", D2, 2)]
    assert found[0].value_usd == Decimal("1442808.27")
    assert db == [(holdings._FUND_REPORT_SQL, "VWITX", TODAY), (holdings._FUND_HOLDINGS_SQL, "VWITX", D2)]


def test_etf_holdings_on_a_date_give_the_latest_report_on_or_before_it(db):
    found = asyncio.run(holdings.usa_etf_holdings("Agg", date(2026, 6, 29)))
    assert [(h.symbol, h.as_of_date, h.line_no) for h in found] == [("AGG", D1, 1), ("AGG", D1, 2)]
    assert db == [(holdings._ETF_REPORT_SQL, "AGG", date(2026, 6, 29)), (holdings._ETF_HOLDINGS_SQL, "AGG", D1)]
    assert asyncio.run(holdings.usa_etf_holdings("AGG", D2))[0].as_of_date == D2


@pytest.mark.parametrize(("reader", "kind", "bad"), [
    (holdings.usa_fund_holdings, "fund", "VFIAX"), (holdings.usa_fund_holdings, "fund", ""),
    (holdings.usa_fund_holdings, "fund", 5),
    (holdings.usa_etf_holdings, "etf", "SPYX"), (holdings.usa_etf_holdings, "etf", " "), (holdings.usa_etf_holdings, "etf", None)])
def test_an_unknown_symbol_raises_before_any_read_of_holdings(db, reader, kind, bad):
    message = f"^{re.escape(repr(bad))} is not a stored {kind}: use one from usa_{kind}_holdings_series\\(\\)$"
    with pytest.raises(ValueError, match=message):
        asyncio.run(reader(bad))
    key = bad.strip().upper() if isinstance(bad, str) else ""
    sql = holdings._FUND_REPORT_SQL if kind == "fund" else holdings._ETF_REPORT_SQL
    assert db == ([(sql, key, TODAY)] if key else [])


@pytest.mark.parametrize("reader", [holdings.usa_fund_holdings, holdings.usa_etf_holdings])
def test_a_date_before_the_first_report_raises(db, reader):
    symbol = "VWITX" if reader is holdings.usa_fund_holdings else "AGG"
    with pytest.raises(ValueError, match=f"^{symbol} has no report on or before 2026-03-30$"):
        asyncio.run(reader(symbol, date(2026, 3, 30)))
    assert len(db) == 1


def test_the_etf_series_are_each_etf_with_its_report_count_and_dates(db):
    assert [s.model_dump() for s in asyncio.run(holdings.usa_etf_holdings_series())] == SERIES
    assert db == [(holdings._ETFS_SQL,)]


def test_the_fund_reports_query_reads_the_sec_rows_only_in_its_first_read_and_in_each_step():
    assert holdings._FUND_REPORTS_SQL.count("WHERE d.source = 'edgar' AND") == 2


@pytest.mark.parametrize("count", [0, 3, 12])
def test_the_fund_series_reads_the_funds_in_parts_and_gives_each_fund_once_in_order(monkeypatch, count):
    funds = [f"FUND{n:02}" for n in range(count)]
    parts = []

    async def read(sql, *args):
        if sql == holdings._FUNDS_SQL:
            return [{"fund_symbol": f} for f in funds]
        assert sql == holdings._FUND_REPORTS_SQL
        parts.append(args[0])
        await asyncio.sleep(0)
        assert len(parts) == holdings._PARTS  # each part starts before the first one ends
        return [{"symbol": f, "reports": 2, "first_date": D1, "latest_date": D2} for f in args[0]]

    monkeypatch.setattr(holdings, "_read", read)
    assert [s.symbol for s in asyncio.run(holdings.usa_fund_holdings_series())] == funds
    assert max(map(len, parts)) - min(map(len, parts)) <= 1
