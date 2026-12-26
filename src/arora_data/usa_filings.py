"""The SEC filings of each company: form, filing date, report period, link, acceptance time, 8-K items, XBRL flag and
size. Source: SEC EDGAR, via filings.filings.

The information on the SEC web site is public information: a user can copy and distribute it without the permission of
the SEC. arora_data has no affiliation with the SEC, and the SEC does not endorse it.

The companies are the companies that filings.filings holds. The main repo's EDGAR job writes them. Each call reads the
table, thus a company that the main repo adds needs no change here. usa_filings_series() gives the tickers.

The table on 2026-12-10 (Coverage report of that date): 3,504,455 rows of 3,759 tickers, in 27 forms as the SEC sends
them: "4" (insider transactions, 70 % of the rows), "8-K", "10-Q", "10-K", their amendments ("4/A", "8-K/A",
"10-K/A", "10-Q/A"), the 13F forms ("13F-HR", "13F-NT", "13FCONP", "13F-E" and their "/A"), the forms of foreign
filers ("20-F", "40-F", "6-K" and their "/A") and old forms ("10-K405", "10-KT", "10-QT"). The main repo writes the
forms of a list of 28 (edgar._FORM_TYPES). The table's CHECK permits 36 forms (main repo migrations 146 and 147). The
main repo does not write the other 8 ("13F", "S-1", "S-3", "S-4", "DEF 14A", "SC 13D", "SC 13G" and "SD").

The functions give the rows as the table stores them, with these rules:
- The history is complete from the start of EDGAR. The FIL-ADD backfill of the main repo (done on 2026-12-10) read
  all the filings of each company at the SEC, and the nightly poll adds each new filing. Most tickers start in 1994
  to 1996: AAPL on 1994-01-26 and JPM on 1994-01-21. A company that came to the SEC later starts later, for example
  ASML on 2002-02-06. Coverage found the first filing equal to the SEC's for 3,611 of 3,611 tickers.
- A company is its ticker, as the table stores it: upper case, and a share class after a dash ("BRK-B"). A dash also
  comes before a unit, right, warrant or preferred share ("PEW-WT"). The table has no index on the CIK, thus the
  functions do not take a CIK. Each filing gives its CIK.
- Each ticker of a company holds the company's filings: the table stores one filing once for each ticker. On
  2026-12-10 GOOG and GOOGL each had 2,049 filings from 2015-10-08, with one CIK.
- After a change of CIK (a new holding company), a ticker has rows under the old and the new CIK, for example XOM.
- A "4" under a ticker can be a trade in the stock of another company, when the company of the ticker is the
  reporting owner: for example GE's Form 4s for GEHC shares. The table does not show which company is the issuer.
- Before FIL-ADD, the main repo stored each 13F form as "13F". The backfill wrote the SEC form, thus no row has the
  form "13F" now. form="13F" gives each stored form that starts with "13F" ("13F-HR", "13F-HR/A", "13F-NT" ...), as
  the main repo's API does. Each other form gives only that form: "10-K" does not give "10-K/A".
- filed_date is the date of the filing at the SEC. period_of_report is the SEC report date (for a "4", the date of the
  transaction). It can be None, and in a few rows it is after filed_date, as at the SEC.
- acceptance_datetime is the time when the SEC accepted the filing, in US/Eastern (the table holds UTC). It is not the
  filing date: use filed_date for that. The SEC gives a filing that it accepts after its cut-off (17:30 ET, 22:00 ET
  for a "4") the next business day as filed_date. A paper filing and a few other filings have a filed_date before the
  acceptance. On 2026-12-10, 2.0 % of the rows (70,180) had an acceptance date in US/Eastern that is not filed_date:
  for example the AAPL 8-K 0000912057-02-029692, accepted 2002-08-02 at 18:59 ET and filed on 2002-08-05. For the
  older filings the SEC gives only a date, thus the time is 00:00 ET: for AAPL and JPM, each filing to April 2002.
- items are the 8-K item codes as the SEC sends them, only for an "8-K" or "8-K/A" (None for each other form). The
  codes before 2004-08-23 are the old codes "1" to "13", and the codes from that date are the new codes ("2.02",
  "9.01" ...). The functions do not change one code system to the other. One 8-K (SPB, 2011) has no items, because
  the SEC sends none.
- is_xbrl is True when the filing has XBRL data. size_bytes is the size of the filing at the SEC, in bytes.
- 3 rows have no acceptance_datetime, is_xbrl or size_bytes: a "4" of GOLF, LOB and RVSB that the SEC does not list
  now. All other rows have them.
- url is the link to the filing document at www.sec.gov, or to the filing folder for some rows (1,749 rows on
  2026-12-05, before the backfill). A "4" links to the SEC's formatted view. The table does not hold the text of the
  filings (its raw_text column is empty), and the functions do not read it.
- The table has no SIC code for a filing or a company. usa_industry() (usa_industry.py) joins the CIK of a ticker to
  filings.sec_companies and its SIC code to filings.industry_classification (the SEC list of SIC codes).
"""
from __future__ import annotations

import asyncio
import datetime as dt

from arora_data import _readers
from arora_data.catalog import _Row
from arora_data.dates import EASTERN, today_et

# Skip scans on the ticker and form indexes: one index probe for each value. A DISTINCT reads the full table (5 s on
# 2026-12-05). One statement for all 3,785 tickers read 5,459 pages from disk on 2026-12-22 (3.4 s, near the 5 s
# timeout of _db). Thus the tickers are read in 5 statements at the same time (= _db.POOL_SIZE), each for a range.
# The bounds only balance the parts (757 tickers each on 2026-12-22): each ticker is in one range, also a new one.
# The database compares the bounds, thus the parts in this order have its sort order.
# The parts are 5 transactions, not one snapshot. A row added between them cannot repeat or lose a stored ticker,
# because a ticker is in one range only: a new ticker is in the list or not, as with a call before or after it.
_TICKER_BOUNDS = ("", "CNOB", "GYRE", "NECB", "SITM")
_TICKERS_SQL = """
WITH RECURSIVE t AS (
  (SELECT ticker FROM filings.filings WHERE ticker >= $1 ORDER BY ticker LIMIT 1)
  UNION ALL
  SELECT n.ticker FROM t, LATERAL (
    SELECT ticker FROM filings.filings WHERE ticker > t.ticker ORDER BY ticker LIMIT 1) n
   WHERE $2::text IS NULL OR t.ticker < $2)
SELECT ticker FROM t WHERE $2::text IS NULL OR ticker < $2
"""

_FORMS_SQL = """
WITH RECURSIVE f AS (
  (SELECT form_type FROM filings.filings ORDER BY form_type LIMIT 1)
  UNION ALL
  SELECT n.form_type FROM f, LATERAL (
    SELECT form_type FROM filings.filings WHERE form_type > f.form_type ORDER BY form_type LIMIT 1) n)
SELECT form_type FROM f
"""

_TICKER_SQL = "SELECT EXISTS (SELECT 1 FROM filings.filings WHERE ticker = $1) AS found"

# The ticker index finds the rows. Never select raw_text: it is the large column.
_FILINGS_SQL = """
SELECT ticker, cik, form_type AS form, filed_date, period_of_report, accession_number, filing_url AS url, items,
       acceptance_datetime, is_xbrl, size_bytes
  FROM filings.filings
 WHERE ticker = $1 AND filed_date >= $2 AND filed_date <= $3 AND ($4::text[] IS NULL OR form_type = ANY($4))
 ORDER BY filed_date, accession_number
"""

# Each CIK of the ticker, with its last filing day (after a change of CIK, or when another company had the ticker).
_CIKS_SQL = "SELECT cik, min(filed_date) AS first, max(filed_date) AS last FROM filings.filings WHERE ticker = $1 GROUP BY cik"


class Filing(_Row):
    """One SEC filing of one company."""

    ticker: str
    cik: str
    form: str
    filed_date: dt.date
    period_of_report: dt.date | None
    accession_number: str
    url: str
    items: list[str] | None
    acceptance_datetime: dt.datetime | None
    is_xbrl: bool | None
    size_bytes: int | None


async def _tickers() -> list[str]:
    ranges = zip(_TICKER_BOUNDS, (*_TICKER_BOUNDS[1:], None), strict=True)
    parts = await asyncio.gather(*(_readers._read(_TICKERS_SQL, first, end) for first, end in ranges))
    return [r["ticker"] for part in parts for r in part]


async def _has_ticker(ticker: str) -> bool:
    return (await _readers._read(_TICKER_SQL, ticker))[0]["found"]


async def _forms() -> list[str]:
    return [r["form_type"] for r in await _readers._read(_FORMS_SQL)]


async def _filings(ticker: str, start: dt.date, end: dt.date, forms: list[str] | None) -> list[dict]:
    return await _readers._read(_FILINGS_SQL, ticker, start, end, forms)


async def _ciks(ticker: str) -> dict[str, tuple[dt.date, dt.date]]:
    """The first and the last filing day of each CIK of the ticker."""
    return {r["cik"]: (r["first"], r["last"]) for r in await _readers._read(_CIKS_SQL, ticker)}


async def usa_filings_series() -> list[str]:
    """Each ticker that filings.filings holds, sorted. Source: SEC EDGAR, via filings.filings."""
    return await _tickers()


async def usa_filings(ticker: str, start: dt.date, end: dt.date | None = None, form: str | None = None) -> list[Filing]:
    """The SEC filings of one company, filed from start to end (default: today in US/Eastern), oldest first.
    Source: SEC EDGAR.

    ticker is a ticker from usa_filings_series(), for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is
    "BRK-B"). form (for example "10-K"; any case) keeps only the filings of that form. form="13F" keeps each 13F form
    ("13F-HR", "13F-HR/A", "13F-NT" and the others that start with "13F"). An unknown ticker or form raises
    ValueError.
    """
    end = end or today_et()
    _readers._check_range(start, end)
    key = _readers._ticker(ticker)
    if key is None or not await _has_ticker(key):
        raise ValueError(f"{ticker!r} is not a stored ticker: use a ticker from usa_filings_series(), such as AAPL")
    kept = None
    if form is not None:
        forms = await _forms()
        picked = form.strip().upper() if isinstance(form, str) else None
        # "13F" is each form that starts with "13F" (13F-HR, 13F-NT ...), as in the main repo's API.
        kept = [f for f in forms if f == picked or (picked == "13F" and f.startswith("13F"))]
        if not kept:
            raise ValueError(f"{form!r} is not a stored form: use one of {', '.join(forms)}")
    rows = await _filings(key, start, end, kept)
    for r in rows:  # the table holds UTC; the package gives each time in US/Eastern
        if r["acceptance_datetime"] is not None:
            r["acceptance_datetime"] = r["acceptance_datetime"].astimezone(EASTERN)
    return [Filing(**r) for r in rows]
