"""Read-only checks of transcripts() against prod. Skipped when there is no .env."""
import hashlib
from datetime import date

import pytest

from arora_data import _db, transcripts, sync
from arora_data.dates import today_et

pytestmark = pytest.mark.skipif(not _db.ENV_PATH.exists(), reason="no .env")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


# 124,541 calls on 2026-12-19, the text in TOAST. Only the text of one symbol is read (about 4 MB).
def test_transcripts_series_is_each_symbol_of_the_table():
    rows = query("SELECT symbol, count(*) AS calls, min(call_date) AS first_date, max(call_date) AS latest_date"
                 " FROM transcripts.earnings_calls GROUP BY 1 ORDER BY 1")
    served = sync._sync(transcripts.transcripts_series)()
    assert [s.model_dump() for s in served] == [dict(r) for r in rows]
    assert len(served) > 2000 and {"AAPL", "BF-B"} <= {s.symbol for s in served}


def test_transcripts_of_one_symbol_are_its_rows_by_the_index_oldest_first():
    plan = "\n".join(r[0] for r in query(f"EXPLAIN {transcripts._CALLS_SQL}", "AAPL", None, date(2026, 12, 19)))
    assert "idx_earnings_calls_symbol_date" in plan and "Seq Scan" not in plan, plan
    rows = query("SELECT symbol, fiscal_year, fiscal_quarter, call_date,"
                 " encode(sha256(convert_to(content, 'UTF8')), 'hex') AS sha256"
                 " FROM transcripts.earnings_calls WHERE symbol = 'AAPL' AND call_date <= $1"
                 " ORDER BY call_date, fiscal_year, fiscal_quarter", today_et())
    served = sync._sync(transcripts.transcripts)(" aapl")
    assert [{**c.model_dump(exclude={"content"}), "sha256": hashlib.sha256(c.content.encode()).hexdigest()}
            for c in served] == [dict(r) for r in rows]
    start, end = date(2025, 1, 1), date(2025, 12, 31)
    year = sync._sync(transcripts.transcripts)("AAPL", start, end)
    assert year and year == [c for c in served if c.call_date and start <= c.call_date <= end]  # both bounds apply


def test_transcripts_take_a_dotted_class_and_raise_on_an_unknown_symbol():
    dashed = next(s.symbol for s in sync._sync(transcripts.transcripts_series)() if "-" in s.symbol)
    assert sync._sync(transcripts.transcripts)(dashed.lower().replace("-", ".")) != []
    # A call dated after today (an FMP typo), found from the series: no stored symbol or date is named here.
    late = next(s for s in sync._sync(transcripts.transcripts_series)() if s.latest_date and s.latest_date > today_et())
    day = late.latest_date
    assert day is not None
    assert all(c.call_date and c.call_date <= today_et() for c in sync._sync(transcripts.transcripts)(late.symbol))
    far = sync._sync(transcripts.transcripts)(late.symbol, day, day)  # an end after today gives it
    assert [c.call_date for c in far] == [day]
    with pytest.raises(ValueError, match=r"^'NOPE1' is not a stored symbol: transcripts_series\(\) gives the symbols$"):
        sync._sync(transcripts.transcripts)("NOPE1")
