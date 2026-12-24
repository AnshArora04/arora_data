"""The holdings of US funds and ETFs, line by line, from the public SEC report of each fiscal quarter (Form N-PORT).
Source: SEC EDGAR (Form N-PORT), via holdings.fund_disclosures and holdings.etf_holdings_history.

The information on the SEC web site is public information: a user can copy and distribute it without the permission of
the SEC. arora_data has no affiliation with the SEC, and the SEC does not endorse it.

The funds and ETFs are the ones that the tables hold. The main repo's SEC N-PORT jobs write them. Each call reads the
tables, thus a fund or ETF that the main repo adds needs no change here. usa_fund_holdings_series() and
usa_etf_holdings_series() give each fund and ETF with its number of reports and its first and latest report dates.

The tables on 2026-12-05 (Coverage report of that date):
- holdings.fund_disclosures: the mutual funds of the main repo's flagship list. 187 funds have SEC rows, 5,308 reports
  from 2019-09-30 to 2026-09-30. A weekly job reads the 2 newest reports of each fund again. The history agrees with
  EDGAR: Coverage compared the list of reports of 10 funds, and 4 fund filings and 3 ETF filings by the line count, the
  sums of value and percent, and the counts of CUSIPs and ISINs. The SEC lists about 12,000 fund and ETF series; the
  main repo keeps only the flagship funds.
- holdings.etf_holdings_history: 4,750 ETFs, 11,916 reports from 2023-08-31 to 2026-10-31 (1 to 4 reports for each
  ETF). holdings.etf_nport_filings (the list of the filings that the main repo stored) gives the same 11,916 reports.
  A nightly job adds the new filings. The history is short: about 2.6 reports for each ETF, and EDGAR has about 12
  (from 2019). Some ETFs are missing: an ETF that is not in the SEC ticker map has no SEC rows (for example 573 ETFs
  that trade), and an ETF that leaves the map, or that the map points to a new series, gets no new reports (MDAA,
  ESBG and BIOY missed one in 2026-11). An ETF that stopped filing keeps its last report: its latest_date in
  usa_etf_holdings_series() shows it.

The functions give only the SEC rows: each read keeps the rows with source = 'edgar'. They leave out:
- the rows from FMP (Financial Modeling Prep, a vendor): the rows of 2 funds, and the rows of the 1,321 ETFs of
  holdings.etf_holdings that have only FMP rows. FMP data is not public.
- holdings.etf_holdings (the latest report of each ETF): its SEC rows are a copy of the latest report in
  holdings.etf_holdings_history, except 29 ETFs with old rows that have no report date.

The functions give the rows as the tables store them, with these rules:
- A report is one N-PORT filing. Its date (report_date for a fund, as_of_date for an ETF) is the date of the
  portfolio, not the filing date. The functions give the latest report on or before the date that you give.
- line_no is the position of the holding in the filing. The rows come in the order of the filing.
- The fund rows do not tell which filing gave a report: the table has no accession number, filing date or form. The
  ETF rows give them. When an ETF has an amendment (NPORT-P/A) for a report, the rows are those of the amendment.
- The fund columns and the ETF columns keep the names of their tables. The value in US dollars is value_usd (fund) or
  market_value (ETF). The part of the fund in percent (1.5 is 1.5 %) is pct_value (fund) or weight_percentage (ETF).
- With quote (a currency that forex() can price), the value is the US dollar value times forex("USD", quote) at the
  close of the report date, or of the latest earlier day, for at most 7 days; quote_date names that day. For a fund it
  is the field value_quote, and value_usd stays in US dollars. For an ETF it is market_value. With quote "USD" it is
  the stored value. When there is no such rate, the value is None and the call gives a warning. balance stays as stored
  (a face amount is in the currency of the holding).
- balance is the number of shares or the face amount, in units: "NS" (shares), "PA" (principal amount), "NC"
  (contracts) or "OU" (other units).
- holding_symbol (fund) and asset (ETF) are the ticker of the holding, from the filing or from a CUSIP to ticker map
  of the main repo: asset_from tells which ("filing" or "cusip_map"). It is None when neither gives a ticker.
- The fund rows do not give accepted_date (the time when the SEC accepted the filing): the table has it for fewer
  than 1 % of the rows.
"""
from __future__ import annotations

import asyncio
import datetime as dt
from decimal import Decimal

from arora_data import _fxconv
from arora_data._readers import _read
from arora_data.catalog import _Row
from arora_data.dates import today_et

# holdings.fund_disclosures is a large table (5.2M rows): read it only through uq_fund_disclosures_edgar_line, the
# index (fund_symbol, report_date, line_no) of the SEC rows. A skip scan gives each fund, then each report, with one
# index probe. With a cold cache the 5,308 reports take 4.6 s one after the other, near the 5 s statement timeout of
# _db. Thus the reports are read in _PARTS statements at the same time, each for a part of the funds.
_FUNDS_SQL = """
WITH RECURSIVE f AS (
  (SELECT fund_symbol FROM holdings.fund_disclosures WHERE source = 'edgar' ORDER BY fund_symbol LIMIT 1)
  UNION ALL
  SELECT n.fund_symbol FROM f, LATERAL (
    SELECT fund_symbol FROM holdings.fund_disclosures
     WHERE source = 'edgar' AND fund_symbol > f.fund_symbol ORDER BY fund_symbol LIMIT 1) n)
SELECT fund_symbol FROM f ORDER BY fund_symbol
"""
_PARTS = 5  # = _db.POOL_SIZE: more parts only wait for a connection

_FUND_REPORTS_SQL = """
WITH RECURSIVE r AS (
  SELECT f.fund_symbol, n.report_date FROM unnest($1::text[]) f(fund_symbol), LATERAL (
    SELECT report_date FROM holdings.fund_disclosures d
     WHERE d.source = 'edgar' AND d.fund_symbol = f.fund_symbol ORDER BY report_date LIMIT 1) n
  UNION ALL
  SELECT r.fund_symbol, n.report_date FROM r, LATERAL (
    SELECT report_date FROM holdings.fund_disclosures d
     WHERE d.source = 'edgar' AND d.fund_symbol = r.fund_symbol AND d.report_date > r.report_date
     ORDER BY report_date LIMIT 1) n)
SELECT fund_symbol AS symbol, count(*) AS reports, min(report_date) AS first_date, max(report_date) AS latest_date
  FROM r GROUP BY fund_symbol
"""

_FUND_REPORT_SQL = """
SELECT EXISTS (SELECT 1 FROM holdings.fund_disclosures WHERE fund_symbol = $1 AND source = 'edgar') AS found,
       (SELECT max(report_date) FROM holdings.fund_disclosures
         WHERE fund_symbol = $1 AND source = 'edgar' AND report_date <= $2) AS report_date
"""

_FUND_HOLDINGS_SQL = """
SELECT fund_symbol, cik, report_date, line_no, holding_symbol, asset_from, holding_name, title, cusip, isin, other_id,
       other_id_type, balance, units, currency, value_usd, pct_value, asset_category, issuer_category, inv_country,
       payoff_profile
  FROM holdings.fund_disclosures
 WHERE fund_symbol = $1 AND report_date = $2 AND source = 'edgar'
 ORDER BY line_no
"""

# holdings.etf_nport_filings is small (11,944 rows on 2026-12-05): each stored filing of each ETF. Its stored reports
# are the reports of holdings.etf_holdings_history. An amendment (NPORT-P/A) is a second filing for the same report.
_ETFS_SQL = """
SELECT symbol, count(DISTINCT as_of_date) AS reports, min(as_of_date) AS first_date, max(as_of_date) AS latest_date
  FROM holdings.etf_nport_filings
 WHERE status = 'stored'
 GROUP BY symbol ORDER BY symbol
"""

_ETF_REPORT_SQL = """
SELECT EXISTS (SELECT 1 FROM holdings.etf_nport_filings WHERE symbol = $1 AND status = 'stored') AS found,
       (SELECT max(as_of_date) FROM holdings.etf_nport_filings
         WHERE symbol = $1 AND status = 'stored' AND as_of_date <= $2) AS report_date
"""

_ETF_HOLDINGS_SQL = """
SELECT symbol, as_of_date, filed_date, accession, form_type, line_no, asset, asset_from, name, security_cusip, isin,
       other_id, other_id_type, balance, units, shares_number, weight_percentage, market_value, asset_category,
       payoff_profile
  FROM holdings.etf_holdings_history
 WHERE symbol = $1 AND as_of_date = $2 AND source = 'edgar'
 ORDER BY line_no
"""


class HoldingsSeries(_Row):
    """One fund or ETF, with its number of reports and its first and latest report dates."""

    symbol: str
    reports: int
    first_date: dt.date
    latest_date: dt.date


class FundHolding(_Row):
    """One holding (one line of one N-PORT report) of one mutual fund."""

    fund_symbol: str
    cik: str | None
    report_date: dt.date
    line_no: int | None
    holding_symbol: str | None
    asset_from: str | None
    holding_name: str | None
    title: str | None
    cusip: str | None
    isin: str | None
    other_id: str | None
    other_id_type: str | None
    balance: Decimal | None
    units: str | None
    currency: str | None
    value_usd: Decimal | None
    pct_value: Decimal | None
    asset_category: str | None
    issuer_category: str | None
    inv_country: str | None
    payoff_profile: str | None
    value_quote: Decimal | None = None  # value_usd in quote; None with no quote
    quote: str | None = None  # None: only value_usd
    quote_date: dt.date | None = None


class EtfHolding(_Row):
    """One holding (one line of one N-PORT report) of one ETF."""

    symbol: str
    as_of_date: dt.date
    filed_date: dt.date
    accession: str
    form_type: str
    line_no: int
    asset: str | None
    asset_from: str | None
    name: str | None
    security_cusip: str | None
    isin: str | None
    other_id: str | None
    other_id_type: str | None
    balance: Decimal | None
    units: str | None
    shares_number: int | None
    weight_percentage: Decimal | None
    market_value: Decimal | None
    asset_category: str | None
    payoff_profile: str | None
    quote: str | None = None  # None: the stored value, in US dollars
    quote_date: dt.date | None = None


async def _report(sql: str, kind: str, symbol: object, on: dt.date | None) -> tuple[str, dt.date]:
    """The symbol in upper case and the date of its latest report on or before on (default: today in US/Eastern)."""
    on = on or today_et()
    key = symbol.strip().upper() if isinstance(symbol, str) else ""
    found = (await _read(sql, key, on))[0] if key else None
    if found is None or not found["found"]:
        raise ValueError(f"{symbol!r} is not a stored {kind}: use one from usa_{kind}_holdings_series()")
    if found["report_date"] is None:
        raise ValueError(f"{key} has no report on or before {on}")
    return key, found["report_date"]


async def usa_fund_holdings_series() -> list[HoldingsSeries]:
    """Each mutual fund, with its number of reports and its first and latest report dates. Source: SEC EDGAR
    (Form N-PORT), via holdings.fund_disclosures."""
    funds = [r["fund_symbol"] for r in await _read(_FUNDS_SQL)]
    parts = await asyncio.gather(*(_read(_FUND_REPORTS_SQL, funds[n::_PARTS]) for n in range(_PARTS)))
    return sorted((HoldingsSeries(**r) for part in parts for r in part), key=lambda s: s.symbol)


async def usa_etf_holdings_series() -> list[HoldingsSeries]:
    """Each ETF, with its number of reports and its first and latest report dates. Source: SEC EDGAR (Form N-PORT),
    via holdings.etf_nport_filings."""
    return [HoldingsSeries(**r) for r in await _read(_ETFS_SQL)]


async def usa_fund_holdings(fund: str, date: dt.date | None = None, quote: str | None = None) -> list[FundHolding]:
    """The holdings of one mutual fund in its latest report on or before date (default: today in US/Eastern), in the
    order of the filing. Source: SEC EDGAR (Form N-PORT).

    fund is a fund from usa_fund_holdings_series(), for example "VWITX" (any case and spacing). An unknown fund, or a
    date before the fund's first report, raises ValueError.
    quote is None or a currency that forex() can price, such as "EUR": value_quote is then the value in quote at the
    report date (see the module text). Another quote raises ValueError before the read.
    """
    quote = await _fxconv.check_quote(quote, "values")
    key, report_date = await _report(_FUND_REPORT_SQL, "fund", fund, date)
    rows = await _read(_FUND_HOLDINGS_SQL, key, report_date)
    if quote is not None:
        rows = await _fxconv.usd_in_quote([{**r, "value_quote": r["value_usd"]} for r in rows], quote, "value_quote",
                                          "report_date", f"holdings of {key}")
    return [FundHolding(**r) for r in rows]


async def usa_etf_holdings(etf: str, date: dt.date | None = None, quote: str | None = None) -> list[EtfHolding]:
    """The holdings of one ETF in its latest report on or before date (default: today in US/Eastern), in the order of
    the filing. Source: SEC EDGAR (Form N-PORT).

    etf is an ETF from usa_etf_holdings_series(), for example "AGG" (any case and spacing). An unknown ETF, or a date
    before the ETF's first report, raises ValueError.
    quote is None (US dollars) or a currency that forex() can price, such as "EUR": market_value is then in quote at
    the report date (see the module text). Another quote raises ValueError before the read.
    """
    quote = await _fxconv.check_quote(quote, "values")
    key, report_date = await _report(_ETF_REPORT_SQL, "etf", etf, date)
    rows = await _read(_ETF_HOLDINGS_SQL, key, report_date)
    if quote is not None:
        rows = await _fxconv.usd_in_quote(rows, quote, "market_value", "as_of_date", f"holdings of {key}")
    return [EtfHolding(**r) for r in rows]
