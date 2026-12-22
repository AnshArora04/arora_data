"""The stock trades that members of the US Senate and the US House of Representatives disclose (Periodic Transaction
Reports under the STOCK Act). Source: FMP (Financial Modeling Prep), via gov.senate_trading and gov.house_trading.

FMP data is for internal use only: do not publish the rows.

One function serves the two tables, because they have the same columns (the member id is senate_id in one and member_id
in the other). The tables on 2026-12-19, all rows from FMP:
- gov.senate_trading: 9,324 trades, transaction dates from 2014-04-29 to 2026-12-01.
- gov.house_trading: 13,168 trades, transaction dates from 2017-08-21 to 2026-12-14. Before 2024 it has only a few rows
  each year (446 in 2024, 6,684 in 2025), thus it is not a full history of the House.

congress_trades() gives the rows as the tables store them, with these rules:
- transaction_date is the date of the trade. disclosure_date is the date of the report, often weeks later (the law
  permits 45 days, and some reports are late). Thus a recent period gets more rows when the reports come in.
- amount is the range that the member discloses, as text (for example "$1,001 - $15,000"), not an amount. The House
  has some other forms of the text (for example "$1,000 - $15,000" and "$15,001 -").
- owner is "Self", "Spouse", "Joint", "Child" or "Dependent", or None (most House rows). transaction_type is, for
  example, "Purchase", "Sale", "Sale (Full)", "Sale (Partial)" or "Exchange", as the member writes it.
- district is the state for a senator (for example "AL") and the state and district for a representative ("CA17").
- symbol is the ticker that FMP found for the asset, or None (985 Senate and 672 House rows: bonds, funds and other
  assets). FMP writes a share class in 3 forms ("BRK-B", "BRK.B" and "BRK/B"), and some symbols are not tickers (for
  example 2 tickers in one text for a spin-off, or a coin). A search by ticker finds the 3 forms of the class.
"""
from __future__ import annotations

import datetime as dt

from arora_data._readers import _check_range, _read
from arora_data.catalog import _Row
from arora_data.dates import today_et

# The member id column of each chamber's table. Table and column names come only from here.
_CHAMBERS = {"senate": ("gov.senate_trading", "senate_id"), "house": ("gov.house_trading", "member_id")}

_COLUMNS = """symbol, {id} AS member_id, first_name, last_name, office, district, transaction_date, disclosure_date, owner,
       asset_description, asset_type, transaction_type, amount, capital_gains_over_200, comment, link"""

# The (symbol, transaction_date DESC) index serves a read by ticker.
_TICKER_SQL = {chamber: f"""
SELECT {_COLUMNS.format(id=member_id)}
  FROM {table}
 WHERE symbol = ANY($1) AND transaction_date >= $2 AND transaction_date <= $3
 ORDER BY transaction_date, last_name, first_name, symbol, asset_description, transaction_hash
""" for chamber, (table, member_id) in _CHAMBERS.items()}  # noqa: S608 - table and column names are constants

# shortcut: no index on transaction_date, thus a read with no ticker reads the whole table (9,324 and 13,168 rows on
# 2026-12-19, under 10 ms); add an index in the main repo if the tables grow past about 100,000 rows.
_RANGE_SQL = {chamber: f"""
SELECT {_COLUMNS.format(id=member_id)}
  FROM {table}
 WHERE transaction_date >= $1 AND transaction_date <= $2
 ORDER BY transaction_date, last_name, first_name, symbol, asset_description, transaction_hash
""" for chamber, (table, member_id) in _CHAMBERS.items()}  # noqa: S608 - table and column names are constants


class CongressTrade(_Row):
    """One trade that one member of Congress disclosed."""

    symbol: str | None
    member_id: str | None
    first_name: str | None
    last_name: str | None
    office: str | None
    district: str | None
    transaction_date: dt.date
    disclosure_date: dt.date | None
    owner: str | None
    asset_description: str | None
    asset_type: str | None
    transaction_type: str | None
    amount: str | None
    capital_gains_over_200: bool | None
    comment: str | None
    link: str | None


def _forms(ticker: str) -> list[str]:
    """The 3 forms in which FMP writes a share class: "BRK-B", "BRK.B" and "BRK/B"."""
    key = ticker.strip().upper().replace(".", "-").replace("/", "-")
    return [key] if "-" not in key else [key, key.replace("-", "."), key.replace("-", "/")]


async def congress_trades(
    chamber: str, ticker: str | None = None, start: dt.date | None = None, end: dt.date | None = None
) -> list[CongressTrade]:
    """The trades that members of one chamber disclosed, with a transaction date from start (default: the first) to
    end (default: today in US/Eastern), oldest first. Source: FMP.

    chamber is "senate" or "house". ticker, for example "NVDA" or "BRK-B" (any case and spacing; "BRK.B" and "BRK/B"
    are "BRK-B"), gives only the trades in that ticker. A ticker with no trade gives an empty list, not an error. A
    trade that is not reported yet is not in the list: see disclosure_date.
    """
    if chamber not in _CHAMBERS:
        raise ValueError(f"chamber must be one of {', '.join(_CHAMBERS)}, not {chamber!r}")
    start, end = start or dt.date.min, end or today_et()
    _check_range(start, end)
    if ticker is None:
        rows = await _read(_RANGE_SQL[chamber], start, end)
    elif isinstance(ticker, str) and ticker.strip():
        rows = await _read(_TICKER_SQL[chamber], _forms(ticker), start, end)
    else:
        raise ValueError(f"{ticker!r} is not a ticker")
    return [CongressTrade(**r) for r in rows]
