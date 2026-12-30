"""Read-only checks of share_float() against prod. Skipped when there is no login. The asserts print no FMP values."""
import datetime as dt
import warnings
from decimal import Decimal

import pytest

from arora_data import _db, share_float, sync
from arora_data.dates import today_et

pytestmark = pytest.mark.skipif(not _db._found_dsn(), reason="no login")


async def _query(sql, *args):
    async with _db.connection() as conn:
        return await _db.fetch(conn, sql, *args)


def query(sql, *args):
    return sync._sync(_query)(sql, *args)


def by_week(rows):
    """The rows (date first, oldest first) by the rules of the function, in another way: day by day, (Friday, *row)."""
    if not rows:
        return []
    days, out, waiting, last, seen = {r[0]: r for r in rows}, [], [], None, None
    day = rows[0][0] - dt.timedelta(rows[0][0].weekday())
    while day <= max(days) + dt.timedelta(6):
        seen = days.get(day, seen)
        if day.weekday() == 6:  # Sunday: the week is complete
            friday = day - dt.timedelta(2)
            if seen:
                if len(waiting) <= 26:
                    out += [(f, *last) for f in waiting]
                out.append((friday, *seen))
                waiting, last, seen = [], seen, None
            else:
                waiting.append(friday)
        day += dt.timedelta(1)
    today = today_et()
    # A hole before the values of this week has no row yet: these values come on Friday.
    ready = [r for r in rows if r[0] + dt.timedelta(4 - r[0].weekday()) <= today]
    return [r for r in out if r[0] <= today] if len(ready) == len(rows) else by_week(ready)


def served(ticker, *days):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        got = sync._sync(share_float.share_float)(ticker, *days)
    return [(r.date, r.value_date, r.free_float_pct, r.float_shares, r.outstanding_shares) for r in got]


def test_share_float_has_one_row_for_each_week_on_its_friday():
    rows = [tuple(r) for r in query("SELECT date, free_float_pct, float_shares, outstanding_shares"
                                    " FROM reference.share_float WHERE symbol = 'AAPL' ORDER BY date")]
    want, start, end = by_week(rows), dt.date(2026, 7, 1), dt.date(2026, 12, 18)
    right = served("aapl") == want
    right &= served("aapl", start, end) == [r for r in want if start <= r[0] <= end] != []
    right &= len(want) > 20 and {r[0].weekday() for r in want} == {4}
    assert right


def test_unknown_ticker_raises():
    with pytest.raises(ValueError, match="is not a ticker"):
        sync._sync(share_float.share_float)("NOT-A-TICKER")


def test_only_the_ticker_that_is_farther_from_100_percent_gets_its_last_good_float_or_none():
    companies = [r["tickers"] for r in query("""
        SELECT array_agg(p.ticker) AS tickers FROM reference.company_profiles p JOIN reference.tickers t USING (ticker)
         WHERE t.is_active AND p.cik <> '' AND p.is_etf IS NOT TRUE GROUP BY p.cik HAVING count(*) > 1""")]
    stored: dict = {}
    for r in query("SELECT symbol, date, free_float_pct, float_shares, outstanding_shares FROM reference.share_float"
                   " WHERE symbol = ANY($1) ORDER BY date", sum(companies, [])):
        stored.setdefault(r["symbol"], []).append(tuple(r)[1:])
    # (ticker, date): a float that another ticker has on any date, 2 times more or less shares, farther from 100 %
    copies = set()
    pairs = [(a, b) for tickers in companies for a in tickers for b in tickers if a != b]
    for a, b in pairs:
        for day, _, shares, total in stored.get(a, []):
            same = [(abs((d - day).days), d, t) for d, _, s, t in stored.get(b, []) if t and s == shares]
            other_total = min(same)[2] if same else None
            if (shares and total and other_total
                    and not Decimal("0.5") <= total / other_total <= 2
                    and abs(1 - shares / total) > abs(1 - shares / other_total)):
                copies.add((a, day))
    assert copies
    affected = {ticker for ticker, _ in copies}
    for ticker in sorted(affected | {b for a, b in pairs if a in affected}):
        others = {row[2] for tickers in companies if ticker in tickers for t in tickers if t != ticker
                  for row in stored.get(t, [])}
        want = []
        for day, pct, shares, total in stored.get(ticker, []):
            value = pct, shares
            if (ticker, day) in copies:  # the newest earlier float above 0 with a percent, that no other ticker has
                good = [(p, s) for d, p, s, t in stored[ticker]
                        if d < day and p and s and t and s not in others and Decimal("0.5") <= t / total <= 2]
                value = good[-1] if good else (None, None)
            want.append((day, *value, total))
        wrong = [g[0] for g, w in zip(served(ticker), by_week(want), strict=True) if g != w]
        assert not wrong, (ticker, len(wrong))


def test_the_read_uses_the_symbol_index():
    plan = "\n".join(r[0] for r in query("EXPLAIN " + share_float._FLOAT_SQL.replace("$1", "ARRAY['AAPL']")))
    assert "Index" in plan and "Seq Scan" not in plan, plan
