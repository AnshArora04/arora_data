"""The market-wide calendars of FMP: earnings dates, dividends, stock splits and IPOs, also with future dates.
Source: FMP, via events.earnings_calendar, events.dividends_calendar, events.splits_calendar and events.ipos_calendar.

The main repo reads the 4 calendars each night, for the dates from 7 days before to 90 days after the day (US/Eastern),
and adds or updates the rows. The main repo change 3e6f814 (authored 2026-12-06, #637) reads the earnings and
dividends calendars in 7-day pieces, because one read gives at most about 4,000 rows. The run of 2026-12-20 wrote
24,042 earnings rows.

The tables on 2026-12-20 at 11:05 ET:
- earnings_calendar: 58,462 rows of 29,288 symbols, dates from 2026-08-11 to 2027-03-20 (25,886 after 2026-12-20).
  The table has no earnings date before 2026-08-11, but the other 3 tables start on 2026-06-08.
- dividends_calendar: 40,710 rows of 23,740 symbols, ex-dates from 2026-06-08 to 2027-03-19 (4,705 after 2026-12-20).
- splits_calendar: 1,632 rows of 1,378 symbols, dates from 2026-06-08 to 2027-02-12 (87 after 2026-12-20).
- ipos_calendar: 691 rows of 641 symbols, dates from 2026-06-08 to 2026-12-21 (4 after 2026-12-20).

The functions give the rows as the tables store them, with these rules:
- symbol is the FMP symbol. A US share class has a dash ("BRK-B"). A symbol of an exchange outside the US has a dot
  and the suffix of the exchange (for example ".T", ".L" or ".TO"): 58 % of the earnings rows. Thus the symbol filter
  changes only the case and the spaces at the ends, never a dot.
- An event that FMP moves to a new date gets a new row, and the old row stays (main repo #409). Thus one event can
  have 2 rows: 7,520 pairs of earnings rows of one symbol are less than 30 days apart, 867 pairs of dividend rows less
  than 5 days apart (frequency not daily or weekly), 171 pairs of split rows less than 30 days apart (157 with the
  same ratio) and 50 pairs of IPO rows less than 60 days apart. The functions do not remove these rows.
- Each value is the value of the last read of its row. The amounts are in the currency of the listing or of the
  report, and no column gives the currency: do not compare them across exchanges.

earnings_calendar():
- eps_actual and revenue_actual are None until the company reports. Only 2,212 rows have an eps_actual and 1,436 a
  revenue_actual, all dated from 2026-11-01. The rows dated 2026-08 to 2026-10 have no actual value, because no read
  gave them again after their date: 30,426 of the 32,576 rows dated on or before 2026-12-20 have no eps_actual.
  62 rows dated 2026-12-21 already have an eps_actual.
- Reports dated before 2026-12-06 are also missing: until that day, one read gave at most 4,000 rows, thus a report
  that FMP added late did not come in. On 2026-12-20, 95 active large or mid tickers had no row in the last 120 days
  (some of them are preferred shares or notes; Coverage proof E1). Thus no row does not show that there was no report.
- eps_estimated is None in 24,401 rows and revenue_estimated in 18,335. EPS is per share. Revenue is in the currency of
  the report: revenue_estimated goes up to 2.2e14. No EPS or revenue value is 0.
- 517 earnings dates are on a Saturday or a Sunday.
- last_updated is the date of the last change at FMP (no None).

dividends_calendar():
- dividend is the amount per share. adj_dividend is that amount adjusted for the later splits (it is not equal to
  dividend in 4 rows). Each is None in 1 row.
- record_date, payment_date and declaration_date are None in 311, 686 and 25,706 rows. record_date is before ex_date
  in 3,952 rows, payment_date in 22 rows.
- yield_pct is the yield of FMP in percent (4.0 is 4 %), the same unit as market.dividends (median ratio 1.0 over the
  3,928 rows that the 2 tables have). It is 0 in 384 rows, below 0 in 1 row and above 100 in 439 rows.
- frequency is the label of FMP: Quarterly, Monthly, Semi-Annual, Annual, Irregular, Weekly, Special, Daily or
  Bi-Weekly (no None).

splits_calendar():
- numerator new shares for denominator old shares. All values are whole numbers from 1, thus no denominator is 0. A
  reverse split has numerator < denominator (1,083 rows). 1 row is 1:1, and 51 rows have a value above 1,000.
- split_type is the label of FMP: "stock-split" (1,491 rows), "stock-dividend", "adr-change", "bonus-issue",
  "spin-off", or None (92 rows, all reverse splits).

ipos_calendar():
- company, exchange ("NASDAQ" or "NYSE") and actions ("Expected" or "Priced") have a value in all rows. actions is the
  status on the last read: 654 rows dated before 2026-12-20 still say "Expected".
- shares, price_range and market_cap are None in 566, 662 and 599 rows. price_range is text such as "10.00 - 12.00"
  or "10.00", with no "$". market_cap is the expected market capitalization of FMP, from 0.8 million to 825 million.
  In the 23 rows with the 3 values, market_cap / (shares x the low price) has a 10th to 90th percentile of 1.0 to
  1.6 (median 1.3).
- The table does not hold 2 fields of FMP: daa and dealSize.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data._readers import _check_range, _read
from arora_data.catalog import _Row
from arora_data.dates import today_et

# With a symbol the primary key (symbol, date) serves each read, with no symbol the index (date DESC).
_EARNINGS_SQL = """
SELECT symbol, date, eps_actual, eps_estimated, revenue_actual, revenue_estimated, last_updated
  FROM events.earnings_calendar
 WHERE date >= $1 AND date <= $2 AND ($3::text IS NULL OR symbol = $3)
 ORDER BY date, symbol
"""
_DIVIDENDS_SQL = """
SELECT symbol, ex_date, record_date, payment_date, declaration_date, dividend, adj_dividend, yield_pct, frequency
  FROM events.dividends_calendar
 WHERE ex_date >= $1 AND ex_date <= $2 AND ($3::text IS NULL OR symbol = $3)
 ORDER BY ex_date, symbol
"""
_SPLITS_SQL = """
SELECT symbol, date, numerator, denominator, split_type
  FROM events.splits_calendar
 WHERE date >= $1 AND date <= $2 AND ($3::text IS NULL OR symbol = $3)
 ORDER BY date, symbol
"""
_IPOS_SQL = """
SELECT symbol, date, company, exchange, actions, shares, price_range, market_cap
  FROM events.ipos_calendar
 WHERE date >= $1 AND date <= $2 AND ($3::text IS NULL OR symbol = $3)
 ORDER BY date, symbol
"""


class EarningsCalendarEvent(_Row):
    """One earnings date of one symbol: the EPS and revenue estimates, and the actual values after the report."""

    symbol: str
    date: dt.date
    eps_actual: Decimal | None
    eps_estimated: Decimal | None
    revenue_actual: Decimal | None
    revenue_estimated: Decimal | None
    last_updated: dt.date | None


class DividendCalendarEvent(_Row):
    """One dividend of one symbol, by its ex-date."""

    symbol: str
    ex_date: dt.date
    record_date: dt.date | None
    payment_date: dt.date | None
    declaration_date: dt.date | None
    dividend: Decimal | None
    adj_dividend: Decimal | None
    yield_pct: Decimal | None
    frequency: str | None


class SplitCalendarEvent(_Row):
    """One split of one symbol: numerator new shares for denominator old shares."""

    symbol: str
    date: dt.date
    numerator: Decimal | None
    denominator: Decimal | None
    split_type: str | None


class IpoCalendarEvent(_Row):
    """One IPO of one symbol on one exchange."""

    symbol: str
    date: dt.date
    company: str | None
    exchange: str | None
    actions: str | None
    shares: int | None
    price_range: str | None
    market_cap: Decimal | None


async def _calendar(sql: str, start: dt.date, end: dt.date | None, symbol: str | None) -> list[dict]:
    """The rows of one calendar from start to end (default: today in US/Eastern), read with sql."""
    if end is None:
        end = today_et()
        if start > end:
            raise ValueError(f"start {start} is after today ({end}), the default end: give an end for future dates")
    _check_range(start, end)
    # No "." to "-": a dot starts the suffix of an exchange outside the US.
    return await _read(sql, start, end, None if symbol is None else symbol.strip().upper())


async def earnings_calendar(start: dt.date, end: dt.date | None = None,
                            symbol: str | None = None) -> list[EarningsCalendarEvent]:
    """The earnings dates from start to end (default: today in US/Eastern), by date then symbol. Source: FMP.

    The calendar has future dates: give a later end for the reports to come. symbol (the FMP symbol, for example "AAPL"
    or "BRK-B"; any case) keeps only the rows of that symbol, and None gives all symbols. A symbol with no row gives [].
    eps_actual and revenue_actual are None until the company reports. On 2026-12-20, some reports and most
    actual values from before 2026-12-06 were missing (see the module text).
    """
    return [EarningsCalendarEvent(**r) for r in await _calendar(_EARNINGS_SQL, start, end, symbol)]


async def dividends_calendar(start: dt.date, end: dt.date | None = None,
                             symbol: str | None = None) -> list[DividendCalendarEvent]:
    """The dividends with an ex-date from start to end (default: today in US/Eastern), by ex-date then symbol.
    Source: FMP.

    The calendar has future ex-dates: give a later end for the dividends to come. symbol (the FMP symbol, for example
    "AAPL" or "BRK-B"; any case) keeps only the rows of that symbol, and None gives all symbols. A symbol with no row
    gives []. yield_pct is in percent.
    """
    return [DividendCalendarEvent(**r) for r in await _calendar(_DIVIDENDS_SQL, start, end, symbol)]


async def splits_calendar(start: dt.date, end: dt.date | None = None,
                          symbol: str | None = None) -> list[SplitCalendarEvent]:
    """The stock splits from start to end (default: today in US/Eastern), by date then symbol. Source: FMP.

    The calendar has future dates: give a later end for the splits to come. symbol (the FMP symbol, for example "AAPL"
    or "BRK-B"; any case) keeps only the rows of that symbol, and None gives all symbols. A symbol with no row gives [].
    A split gives numerator new shares for denominator old shares.
    """
    return [SplitCalendarEvent(**r) for r in await _calendar(_SPLITS_SQL, start, end, symbol)]


async def ipos_calendar(start: dt.date, end: dt.date | None = None,
                        symbol: str | None = None) -> list[IpoCalendarEvent]:
    """The IPOs from start to end (default: today in US/Eastern), by date then symbol. Source: FMP.

    The calendar has future dates: give a later end for the IPOs to come. symbol (for example "ABCD"; any case) keeps
    only the rows of that symbol, and None gives all symbols. A symbol with no row gives []. actions ("Expected" or
    "Priced") is the status on the last read of the row.
    """
    return [IpoCalendarEvent(**r) for r in await _calendar(_IPOS_SQL, start, end, symbol)]
