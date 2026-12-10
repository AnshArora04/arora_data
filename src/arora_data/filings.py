"""The SEC filings of each company: form, filing date, report period and link. Source: SEC EDGAR, via
filings.filings.

The information on the SEC web site is public information: a user can copy and distribute it without the permission of
the SEC. arora_data has no affiliation with the SEC, and the SEC does not endorse it.

The companies are the companies that filings.filings holds. The main repo's EDGAR job writes them. Each call reads the
table, thus a company that the main repo adds needs no change here. filings_series() gives the tickers.

The table on 2026-12-05 (Coverage report of that date): 1,899,397 rows of 3,590 tickers, filed from 1994-01-04, in 5
forms: "4" (insider transactions, 71 % of the rows), "8-K", "10-Q", "10-K" and "13F". From FIL-ADD PR-B (main repo),
the nightly poll writes each new row with its form as the SEC sends it, from a list of 28 forms (edgar._FORM_TYPES):
also the amendments ("10-K/A", "10-Q/A", "8-K/A", "4/A"), "13F-HR", "13F-HR/A", "13F-NT", "20-F", "40-F", "6-K" and
old forms such as "10-K405". The table's CHECK permits 36 forms (main repo migration 146). The poll does not write the
other 8 ("13F", "S-1", "S-3", "S-4", "DEF 14A", "SC 13D", "SC 13G" and "SD"). The older rows keep their form.

The functions give the rows as the table stores them, with these rules:
- The history is not complete. The main repo reads only the latest block of each company at the SEC: about 1,000
  filings, or at least 1 year. The table keeps the older rows that it read before, but most older filings are not in
  it. Thus the first date depends on how much a company files: AAPL starts in 2015, and the latest block of JPM
  starts on 2025-12-05 (the table's JPM rows start on 2025-04-11).
- A company is its ticker, as the table stores it: upper case, and a share class after a dash ("BRK-B"). A dash also
  comes before a unit, right, warrant or preferred share ("PEW-WT"). The table has no index on the CIK, thus the
  functions do not take a CIK. Each filing gives its CIK.
- Each ticker of a company holds the company's filings, and the lists can differ in their older rows: on 2026-12-05
  GOOG had 676 filings from 2023-04-27 and GOOGL 757 from 2022-11-15, with one CIK.
- After a change of CIK (a new holding company), a ticker has rows under the old and the new CIK, for example XOM.
- A "4" under a ticker can be a trade in the stock of another company, when the company of the ticker is the
  reporting owner: for example GE's Form 4s for GEHC shares. The table does not show which company is the issuer.
- Before FIL-ADD PR-B, the main repo stored each 13F form as "13F": the report (13F-HR), its amendment (13F-HR/A),
  the notice (13F-NT) and 13FCONP. The rows after it have the SEC form. form="13F" gives each 13F form: the "13F"
  rows and each stored form that starts with "13F", as the main repo's API does. Each other form gives only that form:
  "10-K" does not give "10-K/A". Before FIL-ADD PR-B the table holds no amendment of the other forms and no other
  form (for example 20-F or 6-K), thus a foreign filer has no rows.
- filed_date is the date of the filing at the SEC. period_of_report is the SEC report date (for a "4", the date of the
  transaction). It can be None, and in a few rows it is after filed_date, as at the SEC.
- url is the link to the filing document at www.sec.gov, or to the filing folder for 1,749 rows. A "4" links to the
  SEC's formatted view. The table does not hold the text of the filings (its raw_text column is empty), and the
  functions do not read it.
- The table has no SIC code for a filing or a company. industry() (industry.py) joins the CIK of a ticker to
  filings.sec_companies and its SIC code to filings.industry_classification (the SEC list of SIC codes).
"""
from __future__ import annotations

import datetime as dt

from arora_data import _readers
from arora_data._db import connection, fetch
from arora_data.catalog import _Row
from arora_data.dates import today_et

# Skip scans on the ticker and form indexes: one index probe for each value. A DISTINCT over the 1.9M rows reads the
# full table (5 s on 2026-12-05). The 3,590 tickers took 0.1 s with a warm cache and about 3 s with a cold one,
# because only 5 % of the table pages were all-visible, thus each probe also reads a table page.
# shortcut: near the 5 s timeout of _db with a cold cache; a VACUUM of filings.filings (main repo) makes it fast.
_TICKERS_SQL = """
WITH RECURSIVE t AS (
  (SELECT ticker FROM filings.filings ORDER BY ticker LIMIT 1)
  UNION ALL
  SELECT n.ticker FROM t, LATERAL (
    SELECT ticker FROM filings.filings WHERE ticker > t.ticker ORDER BY ticker LIMIT 1) n)
SELECT ticker FROM t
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
SELECT ticker, cik, form_type AS form, filed_date, period_of_report, accession_number, filing_url AS url
  FROM filings.filings
 WHERE ticker = $1 AND filed_date >= $2 AND filed_date <= $3 AND ($4::text[] IS NULL OR form_type = ANY($4))
 ORDER BY filed_date, accession_number
"""


class Filing(_Row):
    """One SEC filing of one company."""

    ticker: str
    cik: str
    form: str
    filed_date: dt.date
    period_of_report: dt.date | None
    accession_number: str
    url: str


async def _tickers() -> list[str]:
    async with connection() as conn:
        return [r["ticker"] for r in await fetch(conn, _TICKERS_SQL)]


async def _has_ticker(ticker: str) -> bool:
    async with connection() as conn:
        return (await fetch(conn, _TICKER_SQL, ticker))[0]["found"]


async def _forms() -> list[str]:
    async with connection() as conn:
        return [r["form_type"] for r in await fetch(conn, _FORMS_SQL)]


async def _filings(ticker: str, start: dt.date, end: dt.date, forms: list[str] | None) -> list[dict]:
    async with connection() as conn:
        return [dict(r) for r in await fetch(conn, _FILINGS_SQL, ticker, start, end, forms)]


async def filings_series() -> list[str]:
    """Each ticker that filings.filings holds, sorted. Source: SEC EDGAR, via filings.filings."""
    return await _tickers()


async def filings(ticker: str, start: dt.date, end: dt.date | None = None, form: str | None = None) -> list[Filing]:
    """The SEC filings of one company, filed from start to end (default: today in US/Eastern), oldest first.
    Source: SEC EDGAR.

    ticker is a ticker from filings_series(), for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is
    "BRK-B"). form (for example "10-K"; any case) keeps only the filings of that form. form="13F" keeps each 13F form
    ("13F", "13F-HR", "13F-HR/A", "13F-NT" and the others that start with "13F"). An unknown ticker or form raises
    ValueError.
    """
    end = end or today_et()
    _readers._check_range(start, end)
    key = ticker.strip().upper().replace(".", "-") if isinstance(ticker, str) else None
    if key is None or not await _has_ticker(key):
        raise ValueError(f"{ticker!r} is not a stored ticker: use a ticker from filings_series(), such as AAPL")
    kept = None
    if form is not None:
        forms = await _forms()
        picked = form.strip().upper() if isinstance(form, str) else None
        # "13F" is each 13F form, as in the main repo's API: the legacy "13F" rows and the SEC forms (13F-HR, 13F-NT ...).
        kept = [f for f in forms if f == picked or (picked == "13F" and f.startswith("13F"))]
        if not kept:
            raise ValueError(f"{form!r} is not a stored form: use one of {', '.join(forms)}")
    return [Filing(**r) for r in await _filings(key, start, end, kept)]
