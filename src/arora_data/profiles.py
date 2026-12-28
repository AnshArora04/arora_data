"""The profile of each company in the platform's universe: name, sector, industry, exchange, identifiers (CIK, ISIN,
CUSIP), place, CEO, employees and a snapshot of its price, market cap and volume. Source: FMP (Financial Modeling
Prep), via reference.company_profiles.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-28: 4,415 rows, all from FMP: one row for each of the 4,138 active tickers of reference.tickers
(502 are ETFs), and the last profile of 277 inactive tickers. 1,491 old delisted tickers of reference.tickers have no
profile. The main repo reads the profile of each active ticker again each day. It does not read an inactive ticker
again, thus that row stays as it was on its last read (the last reads of the inactive rows are from 2026-05-31 to
2026-12-19). as_of gives the date of the last read (US/Eastern) of each row.

company_profiles() gives the rows as the table stores them, with these rules:
- price, market_cap, volume, average_volume and beta are FMP's values on the as_of date, not a history. Use the price
  functions for a price on a date.
- instrument_classification is the main repo's class of the ticker: operating_company, structured_wrapper,
  pooled_vehicle, spac_shell or when_issued. is_etf, is_fund and is_adr are FMP's flags.
- Some notes and preferred shares have the class operating_company. Look at company_name too.
- cik is None for 90 rows, and ceo for 55. ceo is an empty text ("") in 410 more rows, and state in 11: a test for None
  only does not find them.
- The table has the FMP columns vendor_security_type and vendor_company_type, but no row has a value in them, thus
  company_profiles() leaves them out. The table does not store 9 FMP fields: the street, the postal code and the
  telephone number, the long name of the exchange, the day's change (2 fields), the range of the year, and 2 marks
  (standard logo, trades now).

With quote (a currency that forex() can price), price, market_cap and last_dividend are in quote: the stored value
times forex(currency, quote) at the close of as_of, or of the latest earlier day, for at most 7 days. quote_date names
that day. A row with no such rate keeps its row with these 3 values None, and the call gives 1 warning. beta, volume
and average_volume are not amounts and stay. A row with no currency makes a quote raise ValueError. On 2026-12-28
every row has currency USD.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data import _fxconv
from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

# fetch() sets the time zone to US/Eastern, thus ingested_at::date is the Eastern date. The table is small (4,415
# rows on 2026-12-28); the unique index on ticker serves _PROFILE_SQL.
_PROFILE_SQL = """
SELECT ticker, company_name, sector, industry, description, website, full_time_employees, city, state, country, ceo,
       beta, market_cap, price, ipo_date, exchange, currency, cik, isin, cusip, image_url, last_dividend, volume,
       average_volume, instrument_classification, is_etf, is_fund, is_adr, ingested_at::date AS as_of
  FROM reference.company_profiles
 WHERE ticker = $1
"""

_PROFILES_SQL = """
SELECT ticker, company_name, sector, industry, description, website, full_time_employees, city, state, country, ceo,
       beta, market_cap, price, ipo_date, exchange, currency, cik, isin, cusip, image_url, last_dividend, volume,
       average_volume, instrument_classification, is_etf, is_fund, is_adr, ingested_at::date AS as_of
  FROM reference.company_profiles
 ORDER BY ticker
"""


class CompanyProfile(_Row):
    """The profile of one ticker, as FMP gave it on as_of."""

    ticker: str
    company_name: str | None
    sector: str | None
    industry: str | None
    description: str | None
    website: str | None
    full_time_employees: int | None
    city: str | None
    state: str | None
    country: str | None
    ceo: str | None
    beta: Decimal | None
    market_cap: Decimal | None
    price: Decimal | None
    ipo_date: dt.date | None
    exchange: str | None
    currency: str | None
    cik: str | None
    isin: str | None
    cusip: str | None
    image_url: str | None
    last_dividend: Decimal | None
    volume: int | None
    average_volume: int | None
    instrument_classification: str | None
    is_etf: bool | None
    is_fund: bool | None
    is_adr: bool | None
    as_of: dt.date
    quote: str | None = None  # None: the stored values, in currency
    quote_date: dt.date | None = None


_AMOUNTS = _fxconv.Amounts(("price", "market_cap", "last_dividend"), currency="currency", day="as_of", until="as_of",
                           lost="price, market_cap and last_dividend")


async def company_profiles(ticker: str | None = None, quote: str | None = None) -> list[CompanyProfile]:
    """The profile of each ticker in reference.company_profiles, by ticker. Source: FMP.

    ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"), gives a list with only the
    profile of that ticker. A ticker that the table does not have raises ValueError: the table holds only the tickers
    of the platform's universe (reference.tickers).
    quote is None (the stored values) or a currency that forex() can price, such as "EUR": price, market_cap and
    last_dividend are then in quote (see the module text). Another quote raises ValueError before the read.

    The list has the inactive tickers too, with their last profile (see as_of): use instrument_classification, is_etf
    and is_fund to select the companies.
    """
    quote = await _fxconv.check_quote(quote, "values")  # first, so a bad quote raises before the profile read
    if ticker is None:
        rows = await _read(_PROFILES_SQL)
    else:
        key = _ticker(ticker)
        rows = await _read(_PROFILE_SQL, key) if key else []
        if not rows:
            raise ValueError(f"{ticker!r} is not a ticker of reference.company_profiles")
    if quote is not None:
        rows = await _fxconv.in_quote(rows, quote, _AMOUNTS, "profiles")
    return [CompanyProfile(**r) for r in rows]
