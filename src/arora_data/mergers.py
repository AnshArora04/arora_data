"""Merger and acquisition filings at SEC: the acquirer, the target and the filing, as FMP (Financial Modeling Prep) lists
them. Source: FMP, via reference.mergers_acquisitions.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-19: 5,038 rows from 1994-01-10 to 2026-12-17, all from FMP. One row is one filing of an
acquirer (symbol) about one target, with the link to the filing at SEC (for example an S-4). It is a list of
filings, not of closed deals: one deal can have more than 1 row, and a deal that did not close stays in the list.

usa_mergers_acquisitions() gives the rows as the table stores them, with these rules:
- transaction_date is the date of the filing, not the date of the deal. accepted_date is the time that SEC accepted
  the filing, as FMP gives it with no time zone (SEC uses US/Eastern). Before about 2001 its time is 00:00.
- symbol is the ticker of the acquirer. 2,398 rows have an acquirer that is not in the platform's universe
  (reference.tickers).
- targeted_symbol is None for 1,450 rows (a private target or a business unit of a company), and targeted_cik is
  None for 3,112 rows. targeted_company_name is the name as the filing writes it, thus it can be a possessive form
  or a short name. FMP reads the name from the text of the filing, and some names are wrong: check the filing (link).
- 20 rows have the same ticker as the acquirer and the target.
- FMP lists only SEC merger filings: a cash deal can be missing.
- The rows of one filing date, time, acquirer and target name (36 groups) come in the order of their table id, thus
  the order is the same on each call.
"""
from __future__ import annotations

import datetime as dt

from arora_data._readers import _check_range, _read, _ticker
from arora_data.catalog import _Row

_FIRST, _LAST = dt.date(1, 1, 1), dt.date(9999, 12, 31)

# The table is small (5,038 rows on 2026-12-19). The indexes on symbol and on targeted_symbol serve _TICKER_SQL.
_ALL_SQL = """
SELECT symbol, company_name, cik, targeted_company_name, targeted_symbol, targeted_cik, transaction_date, accepted_date,
       link
  FROM reference.mergers_acquisitions
 WHERE transaction_date >= $1 AND transaction_date <= $2
 ORDER BY transaction_date, accepted_date, symbol, targeted_company_name, id
"""

_TICKER_SQL = """
SELECT symbol, company_name, cik, targeted_company_name, targeted_symbol, targeted_cik, transaction_date, accepted_date,
       link
  FROM reference.mergers_acquisitions
 WHERE (symbol = $3 OR targeted_symbol = $3) AND transaction_date >= $1 AND transaction_date <= $2
 ORDER BY transaction_date, accepted_date, symbol, targeted_company_name, id
"""


class MergerFiling(_Row):
    """One merger or acquisition filing of an acquirer about one target."""

    symbol: str
    company_name: str | None
    cik: str | None
    targeted_company_name: str
    targeted_symbol: str | None
    targeted_cik: str | None
    transaction_date: dt.date
    accepted_date: dt.datetime | None
    link: str | None


async def usa_mergers_acquisitions(
    ticker: str | None = None, start: dt.date | None = None, end: dt.date | None = None
) -> list[MergerFiling]:
    """The merger and acquisition filings with a transaction_date (the filing date) from start to end, both included,
    oldest first. Source: FMP.

    ticker, for example "MSFT" (any case and spacing; "BRK.B" is "BRK-B"), keeps the filings where the ticker is the
    acquirer (symbol) or the target (targeted_symbol). A ticker with no filings gives an empty list. With no start or
    no end, the range has no limit on that side. start after end raises ValueError.
    """
    first, last = start or _FIRST, end or _LAST
    _check_range(first, last)
    if ticker is None:
        return [MergerFiling(**r) for r in await _read(_ALL_SQL, first, last)]
    key = _ticker(ticker) or ""
    if not key:
        raise ValueError("give a ticker, for example 'MSFT', or None for all the filings")
    return [MergerFiling(**r) for r in await _read(_TICKER_SQL, first, last, key)]
