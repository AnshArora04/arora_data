"""The insider trades of each company, as FMP (Financial Modeling Prep) gives them from SEC Forms 3, 4 and 5. Source:
FMP, via gov.insider_trades.

FMP data is for internal use only: do not publish the rows.

How this differs from usa_insider_trades() (insider.py): usa_insider_trades() reads each SEC filing at call time from SEC
EDGAR (public data), with all the lines of Tables I and II, the owners and the footnotes, and the full history from
2003. usa_fmp_insider_trades() reads only the stored FMP rows: one flat row for each transaction, with no call to SEC, thus
it is fast, but it has fewer fields and a shorter history.

All the rows of the table are from FMP. It is large: usa_fmp_insider_trades() reads it only through its index on (symbol,
transaction_date). On 2026-12-19 each ticker had about its latest 500 to 600 rows, thus its first date is different
for each ticker: from some months ago for a company with many insider trades, from about 20 years ago for one with few.

usa_fmp_insider_trades() gives the rows as the table stores them, with these rules:
- transaction_type is the SEC code and a word, for example "S-Sale", "P-Purchase", "A-Award", "M-Exempt",
  "F-InKind" or "G-Gift". It is None for some rows, for example the holdings of a Form 3.
- acquisition_or_disposition is "A" or "D", and direct_or_indirect is "D" or "I"; either can be None.
- securities_transacted and securities_owned are numbers of shares (securities_owned is after the transaction).
  price is the price of one share; it is 0 for an award or an exercise.
- reporting_cik and reporting_name are the insider. type_of_owner is the role as FMP writes it (for example
  "director, officer: President and CEO"). company_cik is the company.
- url is the index page of the SEC filing: one filing has many rows.
- An amended filing (form_type "3/A", "4/A" or "5/A") does not replace the first one: its line can be a second row
  beside the first line, thus a sum of shares can count both. Use form_type to keep or drop the amendments. Some lines
  are only in the amendment: they are lost when you drop it.
- FMP writes the expiry date of an option as the transaction date of some Form 3 rows, thus a row can have a date
  after today. The default end (today) leaves these rows out; a later end gives them.
- The rows of one filing with the same values come in the order of transaction_hash, thus the order is the same on
  each call.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data._readers import _check_range, _read, _ticker
from arora_data.catalog import _Row
from arora_data.dates import today_et

# The (symbol, transaction_date DESC) index serves this read: the table is large.
_SQL = """
SELECT symbol, transaction_date, filing_date, form_type, company_cik, reporting_cik, reporting_name, type_of_owner,
       transaction_type, acquisition_or_disposition, direct_or_indirect, security_name, securities_transacted, price,
       securities_owned, url
  FROM gov.insider_trades
 WHERE symbol = $1 AND transaction_date >= $2 AND transaction_date <= $3
 ORDER BY transaction_date, filing_date, reporting_cik, url, security_name, transaction_hash
"""


class FmpInsiderTrade(_Row):
    """One insider transaction, as FMP gives it."""

    symbol: str
    transaction_date: dt.date
    filing_date: dt.date | None
    form_type: str | None
    company_cik: str | None
    reporting_cik: str | None
    reporting_name: str | None
    type_of_owner: str | None
    transaction_type: str | None
    acquisition_or_disposition: str | None
    direct_or_indirect: str | None
    security_name: str | None
    securities_transacted: int | None
    price: Decimal | None
    securities_owned: int | None
    url: str | None


async def usa_fmp_insider_trades(
    ticker: str, start: dt.date | None = None, end: dt.date | None = None
) -> list[FmpInsiderTrade]:
    """The insider transactions of one ticker, with a transaction date from start (default: the first) to end
    (default: today in US/Eastern), oldest first. Source: FMP.

    ticker is, for example, "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). A ticker with no row gives an
    empty list, not an error. For the full SEC history with all the fields, use usa_insider_trades().
    """
    if not isinstance(ticker, str) or not ticker.strip():
        raise ValueError(f"{ticker!r} is not a ticker")
    start, end = start or dt.date.min, end or today_et()
    _check_range(start, end)
    key = _ticker(ticker)
    return [FmpInsiderTrade(**r) for r in await _read(_SQL, key, start, end)]
