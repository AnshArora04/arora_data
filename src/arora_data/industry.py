"""The industry of each company: its SIC code (Standard Industrial Classification), the industry title and the SEC office
that reviews its filings. Source: SEC EDGAR, via filings.industry_classification and filings.sec_companies.

The information on the SEC web site is public information: a user can copy and distribute it without the permission of
the SEC. arora_data has no affiliation with the SEC, and the SEC does not endorse it.

The tables on 2026-12-06:
- filings.industry_classification holds SEC's SIC code list: 444 codes, each with its title and its SEC office (for
  example "Office of Manufacturing"). The main repo loaded it from the SEC on 2026-12-06 (before, the rows came from
  FMP) and reads it again each Saturday. The code is text with no leading zeros ("100", not "0100"). The table also
  permits FMP rows (source 'fmp'). The functions read only the SEC rows.
- filings.sec_companies holds the SEC data of each company (filer): CIK, name and SIC code. It has 0 rows until the
  main repo's nightly filings poll fills it (FIL-ADD PR-B). Until then, industries() gives the list with no company
  counts, and industry() gives the company's CIK with no SIC code and a note.

The functions give the rows as the tables store them, with these rules:
- A company is a ticker of filings.filings (filings_series() gives them). industry() takes the CIK of the latest
  filing under the ticker. Thus after a change of CIK (a new holding company) it gives the new CIK: on 2026-12-06 XOM
  had filings under 0000034088 until 2026-07-01 and under 0002115436 from 2026-07-07.
- The SEC gives no SIC code for some companies (its "0000"). Then sic_code, industry_title and office are None. A
  code that is not in the SEC list gives a sic_code with no industry_title and no office.
- A few offices are two offices ("Office of Finance or Office of Crypto Assets") or "Multiple Offices", as the SEC
  writes them.
"""
from __future__ import annotations

from arora_data._db import connection, fetch
from arora_data.catalog import _Row

# shortcut: count(*) over all of filings.sec_companies (no index on sic); fine for one row per SEC filer of the poll
# (about 3,500), slow if the main repo loads all SEC filers; then count in the main repo.
_INDUSTRIES_SQL = """
SELECT i.sic_code, i.industry_title, i.office,
       CASE WHEN EXISTS (SELECT 1 FROM filings.sec_companies) THEN count(c.cik) END AS companies
  FROM filings.industry_classification i
  LEFT JOIN filings.sec_companies c ON c.sic = i.sic_code
 WHERE i.source = 'edgar'
 GROUP BY i.sic_code
 ORDER BY i.sic_code::int
"""

# The GROUP BY makes the planner use the ticker index. An ORDER BY filed_date LIMIT 1 walks the filed_date index of
# the 1.9M rows until it finds the ticker. The ticker's rows (786 for AAPL) took 0.4 s with a cold cache on 2026-12-06.
_INDUSTRY_SQL = """
SELECT f.ticker, f.cik, c.name, c.sic AS sic_code, i.industry_title, i.office, c.cik IS NOT NULL AS loaded
  FROM (SELECT ticker, cik FROM filings.filings WHERE ticker = $1
         GROUP BY ticker, cik ORDER BY max(filed_date) DESC, cik DESC LIMIT 1) f
  LEFT JOIN filings.sec_companies c ON c.cik = f.cik
  LEFT JOIN filings.industry_classification i ON i.sic_code = c.sic AND i.source = 'edgar'
"""


class Industry(_Row):
    """One SIC code of the SEC list."""

    sic_code: str
    industry_title: str | None
    office: str | None
    companies: int | None


class CompanyIndustry(_Row):
    """The SIC code of one company."""

    ticker: str
    cik: str
    name: str | None
    sic_code: str | None
    industry_title: str | None
    office: str | None
    note: str | None


async def _read(sql: str, *args: object) -> list[dict]:
    async with connection() as conn:
        return [dict(r) for r in await fetch(conn, sql, *args)]


async def industries() -> list[Industry]:
    """Each SIC code of the SEC list, with its title, its SEC office and the number of companies in
    filings.sec_companies with that code, by code. companies is None while filings.sec_companies has no rows.
    Source: SEC EDGAR."""
    return [Industry(**r) for r in await _read(_INDUSTRIES_SQL)]


async def industry(ticker: str) -> CompanyIndustry:
    """The SIC code, industry title and SEC office of one company. Source: SEC EDGAR.

    ticker is a ticker from filings_series(), for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is
    "BRK-B"). An unknown ticker raises ValueError. When filings.sec_companies has no row for the company's CIK, the
    result has the CIK, no SIC code, and a note that says so. This is not an error.
    """
    key = ticker.strip().upper().replace(".", "-") if isinstance(ticker, str) else None
    rows = await _read(_INDUSTRY_SQL, key)
    if not rows:
        raise ValueError(f"{ticker!r} is not a stored ticker: use a ticker from filings_series(), such as AAPL")
    r = rows[0]
    loaded = r.pop("loaded")
    note = None if loaded else f"the SEC data of CIK {r['cik']} (filings.sec_companies) is not loaded yet: no SIC code"
    return CompanyIndustry(**r, note=note)
