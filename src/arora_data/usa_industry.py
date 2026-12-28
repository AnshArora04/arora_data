"""The industry of each company: its SIC code (Standard Industrial Classification), the industry title and the SEC office
that reviews its filings. Source: SEC EDGAR, via filings.industry_classification and filings.sec_companies.

The information on the SEC web site is public information: a user can copy and distribute it without the permission of
the SEC. arora_data has no affiliation with the SEC, and the SEC does not endorse it.

The tables:
- filings.industry_classification holds SEC's SIC code list: 444 codes, each with its title and its SEC office (for
  example "Office of Manufacturing"). The main repo loaded it from the SEC on 2026-12-06 (before, the rows came from
  FMP) and reads it again each Saturday. The code is text with no leading zeros ("100", not "0100"). The table also
  permits FMP rows (source 'fmp'). The functions read only the SEC rows.
- filings.sec_companies holds the SEC data of each company (filer) that the main repo's nightly filings poll reads:
  CIK, name, SIC code and the tickers of the company at SEC. On 2026-12-11 it holds 3,592 CIKs: 3,526 with a SIC code
  and 3,458 with tickers. A row stays after its ticker leaves the poll. It is not a list of all SEC filers.

The functions give the rows as the tables store them, with these rules:
- usa_industry() finds the CIK of a ticker in filings.sec_companies first: the row whose tickers hold it. If 2 rows hold
  it, the highest CIK wins. The SEC gives CIKs in sequence, thus this is the newest registration. On 2026-12-11 no
  ticker is in 2 rows. The rows hold 4,427 tickers. 825 of them have no filing in filings.filings, for example PFBC
  (its SEC filings are only of forms that the poll does not keep) and share classes such as ABR-PD.
- A ticker that no row of filings.sec_companies holds falls back to filings.filings (usa_filings_series() gives those
  tickers): the CIK of the latest filing under the ticker. Thus after a change of CIK (a new holding company) it gives
  the new CIK: XOM had filings under 0000034088 until 2026-07-01 and under 0002115436 from 2026-07-07. If
  filings.sec_companies has no row for that CIK, usa_industry() gives the CIK with no SIC code and a note (0 tickers on
  2026-12-11). The poll does not read such a ticker (it is inactive, or SEC renamed it), thus the row does not come
  later.
- The SEC gives no SIC code for some companies (its "" or "0000"): BDCs, closed-end funds and banks that file with
  their bank regulator, for example PFBC. Then sic_code, industry_title and office are None, and no note says
  this. This SIC is not available from the SEC. A code that is not in the SEC list gives a sic_code with no
  industry_title and no office.
- A few offices are two offices ("Office of Finance or Office of Crypto Assets") or "Multiple Offices", as the SEC
  writes them.
"""
from __future__ import annotations

from arora_data._readers import _read, _ticker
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

# shortcut: no index on tickers, so each call reads all of filings.sec_companies (3,592 rows on 2026-12-11; 1 ms);
# add a GIN index on tickers in the main repo if it loads all SEC filers. The highest CIK wins a shared ticker.
_SEC_TICKER_SQL = """
SELECT $1::text AS ticker, c.cik, c.name, c.sic AS sic_code, i.industry_title, i.office, true AS loaded,
       c.tickers AS sec_tickers
  FROM filings.sec_companies c
  LEFT JOIN filings.industry_classification i ON i.sic_code = c.sic AND i.source = 'edgar'
 WHERE $1 = ANY(c.tickers)
 ORDER BY c.cik DESC
 LIMIT 1
"""

# The fallback for a ticker that no row of filings.sec_companies holds.
# The GROUP BY makes the planner use the ticker index. An ORDER BY filed_date LIMIT 1 walks the filed_date index of
# the 1.9M rows until it finds the ticker. The ticker's rows (786 for AAPL) took 0.4 s with a cold cache on 2026-12-06.
_INDUSTRY_SQL = """
SELECT f.ticker, f.cik, c.name, c.sic AS sic_code, i.industry_title, i.office, c.cik IS NOT NULL AS loaded,
       c.tickers AS sec_tickers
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


async def usa_industries() -> list[Industry]:
    """Each SIC code of the SEC list, with its title, its SEC office and the number of companies in
    filings.sec_companies with that code, by code. Source: SEC EDGAR.

    companies counts CIKs, not tickers: a company with 2 share classes counts once. The CIKs are those of the main
    repo's filings poll (3,526 with a SIC code on 2026-12-11), not all SEC filers. A CIK stays in the count after
    its ticker leaves the poll: its SIC code is then the last code that the main repo read. On 2026-12-27, 21 CIKs
    have only inactive tickers and 135 have no stored ticker. companies is None while filings.sec_companies has no rows.
    """
    return [Industry(**r) for r in await _read(_INDUSTRIES_SQL)]


async def usa_industry(ticker: str) -> CompanyIndustry:
    """The SIC code, industry title and SEC office of one company. Source: SEC EDGAR.

    ticker is a ticker of a company at SEC, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B").
    The CIK comes from the tickers of filings.sec_companies, else from the latest filing of the ticker in
    filings.filings. A ticker in neither table raises ValueError. When filings.sec_companies has no row for the CIK
    of the filing, the result has the CIK, no SIC code, and a note that says so. This is not an error.

    When the row comes from a filing and the company has a stored row, the note says that the ticker can be old. It
    names the tickers that the SEC lists for that company, or it says that none is stored. A usual reason is a new
    ticker of the company, or a share class or a warrant that stopped. The SIC code is the stored code of the company,
    not its code at the time of the filing.

    An active ETF has no answer and raises ValueError. When an ETF now uses the old ticker of a company, the result
    can be that company, with the note. Some listed stocks also have no answer: some banks (possibly because
    they report to a bank supervisor and not to the SEC; this is not proved), some foreign listings with no stored
    filing, and some preferred shares with their own ticker.
    """
    key = _ticker(ticker)
    rows = await _read(_SEC_TICKER_SQL, key) or await _read(_INDUSTRY_SQL, key)
    if not rows:
        raise ValueError(f"no company in filings.sec_companies or filings.filings has the ticker {ticker!r}")
    r = rows[0]
    loaded, sec_tickers = r.pop("loaded"), r.pop("sec_tickers") or []
    note = None if loaded else f"filings.sec_companies has no row for CIK {r['cik']}: no SIC code"
    if loaded and key not in sec_tickers:
        listed = f"the SEC lists {', '.join(sec_tickers)}, not {key}," if sec_tickers else "no SEC ticker is stored"
        note = f"{key} comes from a filing and can be an old ticker: {listed} for CIK {r['cik']}"
    return CompanyIndustry(**r, note=note)
