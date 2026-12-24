"""The 13F holdings of 72 large investment managers (superinvestors), from the public SEC report of each quarter (Form
13F-HR). Source: SEC EDGAR (Form 13F), via ownership.institutional_holdings.

The information on the SEC web site is public information: a user can copy and distribute it without the permission of
the SEC. arora_data has no affiliation with the SEC, and the SEC does not endorse it.

The filers are the ones that the table holds. The main repo's SEC 13F job writes them for its curated list of 72
superinvestors (for example Berkshire Hathaway, Citadel, Dodge & Cox). Each call reads the tables, thus a filer that
the main repo adds needs no change here. usa_institutional_holdings_series() gives each filer with its number of quarters
and its first and latest quarter.

The tables on 2026-12-06:
- ownership.institutional_holdings: 177,937 SEC rows in 281 quarters of 72 filers. Most filers have the 4 quarters from
  2025-12-31 to 2026-09-30 (68 filers have 2026-09-30). Older SEC quarters: Greenlight Capital 2023-09-30 and
  2023-12-31, Scion Asset Management 2025-06-30 and 2025-09-30. A weekly job (Wednesday, 12:00 ET) reads the 2 newest
  quarters of each filer again and replaces them. The history agrees with EDGAR: Coverage compared the quarters of the
  72 filers, the total value of 76 filings and 10 amendments. The list of filers is a fixed list of CIKs: a filer
  that moves to a new CIK or stops keeps its last quarter (Pershing Square 2026-03-31, now CIK 0002026053; Oaktree
  2026-06-30, now in the Brookfield filing; Scion 2025-09-30; Greenlight 2023-12-31).
- ownership.institutional_filer_performance: one row for each filer and quarter. A second weekly job (Wednesday,
  12:30 ET) makes its SEC rows from the SEC rows of institutional_holdings. The functions read the list of quarters from
  this small table, because the large table has no index on its source. A quarter that the first job adds shows in
  the functions after the second job. Its SEC rows do not count the option positions, thus a quarter with only
  option positions is not in the list (none on 2026-12-06).

The functions give only the SEC rows: each read keeps the rows with source = 'edgar'. They leave out:
- the rows from FMP (Financial Modeling Prep, a vendor): 3,434 older quarters (2013-03-31 to 2025-09-30) of the same 72
  filers in institutional_holdings. FMP data is not public.
- ownership.institutional_holder_analytics (45.7M rows): FMP rows only.
- ownership.institutional_positions_summary (all 13F filers, one row for each ticker and quarter). The functions do not
  read it. Its SEC rows are public, except ownership_percent, which uses the shares outstanding from FMP
  (reference.share_float).
- the FMP columns of institutional_filer_performance (performance and the comparison with the S&P 500).

The functions give the rows as the table stores them, with these rules:
- A quarter is the period of one 13F report (a calendar quarter end), not the filing date. The functions give the
  latest quarter on or before the date that you give. The SEC rows have no filing date, accepted date or link.
- The main repo adds the lines of one position in a filing (one line for each other manager), and an amendment that
  adds new holdings to the quarter. One row is one position: (security_cusip, share_type, put_call_share).
- value is in US dollars. Before 2023-01-03 the SEC filings gave the value in thousands of dollars, and some filers
  (for example Baupost and Duquesne) still do. The main repo multiplies these values by 1,000.
  The rule: a filer rounds each dollar value of Form 13F to the nearest dollar (Federal Register 2022-13936).
- With quote (a currency that forex() can price), value is the US dollar value times forex("USD", quote) at the close
  of date (the end of the quarter), or of the latest earlier day, for at most 7 days; quote_date names that day. With
  quote "USD" it is the stored value. When there is no such rate, value is None and the call gives a warning.
- shares is the number of shares (share_type "SH") or the principal amount (share_type "PRN"). put_call_share is "Put"
  or "Call" for an option position (shares are the shares under the option), else None. (The FMP rows, which the
  functions leave out, write "PUT" and "CALL".)
- symbol is the ticker from the SEC CUSIP to ticker map (the 13F Securities List). It is None when the map has no
  ticker for the CUSIP (37 % of the rows on 2026-12-06), thus a search by ticker does not find these rows.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data import _fxconv
from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row
from arora_data.dates import today_et

# ownership.institutional_filer_performance is small (5,293 rows on 2026-12-06): one row for each filer and quarter.
_FILERS_SQL = """
SELECT cik, filer_name, count(*) AS quarters, min(date) AS first_date, max(date) AS latest_date
  FROM ownership.institutional_filer_performance
 WHERE source = 'edgar'
 GROUP BY cik, filer_name ORDER BY cik
"""

_FILER_REPORT_SQL = """
SELECT EXISTS (SELECT 1 FROM ownership.institutional_filer_performance WHERE cik = $1 AND source = 'edgar') AS found,
       (SELECT max(date) FROM ownership.institutional_filer_performance
         WHERE cik = $1 AND source = 'edgar' AND date <= $2) AS report_date
"""

# The quarter of a ticker is the latest SEC quarter of any filer: a filer that did not hold the ticker is not in it.
_TICKER_REPORT_SQL = """
SELECT EXISTS (SELECT 1 FROM ownership.institutional_holdings WHERE symbol = $1 AND source = 'edgar') AS found,
       (SELECT max(date) FROM ownership.institutional_filer_performance
         WHERE source = 'edgar' AND date <= $2) AS report_date
"""

# ownership.institutional_holdings is large (1.8M rows): read it only through its index on (cik, date) or on symbol.
_FILER_HOLDINGS_SQL = """
SELECT cik, filer_name, date, security_cusip, symbol, name_of_issuer, title_of_class, shares, share_type,
       put_call_share, value
  FROM ownership.institutional_holdings
 WHERE cik = $1 AND date = $2 AND source = 'edgar'
 ORDER BY value DESC NULLS LAST, security_cusip, share_type, put_call_share
"""

_TICKER_HOLDINGS_SQL = """
SELECT cik, filer_name, date, security_cusip, symbol, name_of_issuer, title_of_class, shares, share_type,
       put_call_share, value
  FROM ownership.institutional_holdings
 WHERE symbol = $1 AND date = $2 AND source = 'edgar'
 ORDER BY value DESC NULLS LAST, cik, security_cusip, share_type, put_call_share
"""


class Filer(_Row):
    """One filer (a 13F investment manager), with its number of SEC quarters and its first and latest quarter."""

    cik: str
    filer_name: str | None
    quarters: int
    first_date: dt.date
    latest_date: dt.date


class InstitutionalHolding(_Row):
    """One position of one filer in one quarter (Form 13F)."""

    cik: str
    filer_name: str | None
    date: dt.date
    security_cusip: str | None
    symbol: str | None
    name_of_issuer: str | None
    title_of_class: str | None
    shares: int | None
    share_type: str | None
    put_call_share: str | None
    value: Decimal | None
    quote: str | None = None  # None: the stored value, in US dollars
    quote_date: dt.date | None = None


async def _report(sql: str, kind: str, given: object, key: str, on: dt.date) -> dt.date:
    """The latest quarter on or before on for key, the filer or ticker in its stored form."""
    found = (await _read(sql, key, on))[0] if key else None
    if found is None or not found["found"]:
        raise ValueError(f"{given!r} is not a {kind} of a stored SEC 13F report")
    if found["report_date"] is None:
        raise ValueError(f"{key} has no SEC 13F report on or before {on}")
    return found["report_date"]


async def usa_institutional_holdings_series() -> list[Filer]:
    """Each filer, with its number of SEC quarters and its first and latest quarter. Source: SEC EDGAR (Form 13F), via
    ownership.institutional_filer_performance."""
    return [Filer(**r) for r in await _read(_FILERS_SQL)]


async def usa_institutional_holdings(
    filer: str | None = None, ticker: str | None = None, date: dt.date | None = None, quote: str | None = None
) -> list[InstitutionalHolding]:
    """The 13F positions in the latest quarter on or before date (default: today in US/Eastern), the largest value
    first. Source: SEC EDGAR (Form 13F).

    filer is the CIK of a filer from usa_institutional_holdings_series(), for example "0001067983" or "1067983" (Berkshire
    Hathaway): all the positions of that filer in its latest quarter. ticker, for example "AAPL" (any case and
    spacing; "BRK.B" is "BRK-B"): the position of each filer in that ticker in the latest SEC quarter of any filer. A
    filer that did not hold the ticker, or that did not file for that quarter yet, is not in the list. Both: the
    positions of the filer in the ticker, in the latest quarter of the filer. An unknown filer or ticker, or a date
    before the first quarter, raises ValueError.

    Before 2025-12-31 only 2 filers have SEC quarters (Greenlight Capital 2023-09-30 and 2023-12-31, Scion Asset
    Management 2025-06-30 and 2025-09-30). Thus a ticker with a date from 2023-09-30 to 2025-12-30 gives the positions
    of 1 filer at most, or an empty list, with no error.

    quote is None (US dollars) or a currency that forex() can price, such as "EUR": value is then in quote at the end
    of the quarter (see the module text). Another quote raises ValueError before the read.
    """
    if filer is None and ticker is None:
        raise ValueError("give a filer, a ticker or both")
    quote = await _fxconv.check_quote(quote, "values")
    rows = await _positions(filer, ticker, date)
    if quote is not None:
        rows = await _fxconv.usd_in_quote(rows, quote, "value", "date", "13F positions")
    return [InstitutionalHolding(**r) for r in rows]


async def _positions(filer: str | None, ticker: str | None, date: dt.date | None) -> list[dict]:
    """The stored rows of usa_institutional_holdings()."""
    on = date or today_et()
    symbol = _ticker(ticker) or ""
    if ticker is not None:
        quarter = await _report(_TICKER_REPORT_SQL, "ticker", ticker, symbol, on)
        if filer is None:
            return await _read(_TICKER_HOLDINGS_SQL, symbol, quarter)
    cik = filer.strip().zfill(10) if isinstance(filer, str) and filer.strip().isdigit() else ""
    quarter = await _report(_FILER_REPORT_SQL, "filer", filer, cik, on)
    rows = await _read(_FILER_HOLDINGS_SQL, cik, quarter)
    return [r for r in rows if ticker is None or r["symbol"] == symbol]
