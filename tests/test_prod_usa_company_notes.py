"""Read-only checks of the report that usa_company_notes() takes, against prod. Skipped when there is no login. No test
sends a call to SEC: the cover page is faked."""
import datetime as dt

import pytest

from arora_data import _db, _sec, sync, usa_company_notes

pytestmark = pytest.mark.skipif(not _db._found_dsn(), reason="no login")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


@pytest.mark.parametrize(("ticker", "day"), [("ko", dt.date(2026, 3, 1)), ("AAPL", dt.date(2020, 10, 30)),
                                             ("ASML", dt.date(2026, 6, 30)), ("brk.b", dt.date(2023, 8, 1))])
def test_the_report_is_the_last_one_filed_on_or_before_the_date(monkeypatch, ticker, day):
    asked = []

    async def get(url, parse):
        asked.append(url)
        return [{"title": "Common Stock", "symbol": None, "exchange": None, "subsidiary": None}]

    monkeypatch.setattr(_sec, "get", get)
    [got] = sync._sync(usa_company_notes.usa_company_notes)(ticker, day)
    [want] = sync._sync(_query)(
        "SELECT cik, form_type, filed_date, accession_number FROM filings.filings WHERE ticker = $1 AND filed_date <= $2"
        " AND form_type IN ('10-K', '10-KT', '10-Q', '10-QT', '20-F') ORDER BY filed_date DESC LIMIT 1",
        got.ticker, day)
    assert (got.form, got.filed_date, got.accession_number) == tuple(want)[1:]
    assert asked == [_sec.archives_url(want["cik"], want["accession_number"], "R1.htm")]
