"""The growth rates and the owner earnings of a company from FMP (Financial Modeling Prep, a vendor). Source: FMP, via
fundamentals.financial_growth and fundamentals.owner_earnings.

FMP data is not public: do not publish the rows.

The tables on 2026-12-28 (all rows have source 'fmp'), after the load of the full FMP history on 2026-12-25:
- financial_growth: 74,989 annual rows of 3,694 tickers (fiscal years 1983 to 2027) and 283,496 quarterly rows
  (281,123 with a fiscal quarter, of 3,429 tickers).
- owner_earnings: 129,670 rows of 3,387 tickers, all quarterly (127,858 with a fiscal quarter, of 3,206 tickers), dates
  from 1995-03-31 to 2026-12-03. FMP gives at most the newest 50 quarters of a ticker, thus the history is shorter than
  the one of the statements.

fiscal_quarter is 1 to 4 for a quarterly row and 0 for an annual row: a quarterly row is one fiscal quarter (the main
repo fetched the quarters again on 2026-12-21). A quarterly row with fiscal_quarter 0 is from an older load, when the
key had no quarter: it is one quarter of its fiscal year, and it stays only where the table has no quarter row with
the same fiscal year and date (2,373 rows in financial_growth and 1,812 in owner_earnings on 2026-12-28; 23 of the
rows in owner_earnings are in a fiscal year that also has quarter rows). For a quarterly series, keep the rows with
fiscal_quarter > 0.

The functions give the rows as the tables store them, oldest fiscal year first, with these rules:
- A growth rate is a fraction against the period before, not a percent: revenue_growth 0.05 is 5 %. The
  ten_y_, five_y_ and three_y_ fields are the growth for each share over 10, 5 and 3 years.
- owners_earnings, growth_capex, maintenance_capex and average_ppe are amounts in reported_currency as FMP gives them
  (average_ppe has a median of 0.2, thus it is not an amount for most rows). owners_earnings_per_share is for each
  share. FMP gives growth_capex and maintenance_capex with both signs: they are above 0 in 30 % and 32 % of the rows.
- date is the end of the period. A ticker can have two rows of one period type on the same date: on 2026-12-28,
  financial_growth has 9 annual pairs, all with two fiscal years, and 17 quarterly pairs, 12 of them with two fiscal
  years. owner_earnings has none. The functions give both rows.
- financial_growth has no quote: it gives rates only. The table does not store 5 FMP fields: the growth of the diluted
  shares and of the growth capex, and FMP's second net income growth for each share over 10, 5 and 3 years.

With quote (a currency that forex() can price), owner_earnings() gives owners_earnings, owners_earnings_per_share,
growth_capex and maintenance_capex in quote: the stored amount times forex(reported_currency, quote) at the close of
date, or of the latest earlier day, for at most 7 days; quote_date names that day. A row already in quote stays as
stored. A row with no such rate keeps its row with no amounts, and the call gives 1 warning. average_ppe stays as stored,
because it is not an amount for most rows. The amounts are flows of a quarter: they use the closing rate, not the average
rate of the quarter. Each row has a reported_currency (2026-12-26); a row with none makes a quote raise
ValueError.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Literal

from arora_data import _fxconv
from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

Period = Literal["annual", "quarterly"]
PERIODS: tuple[str, ...] = ("annual", "quarterly")


class _Period(_Row):
    ticker: str
    period: str
    fiscal_year: int
    fiscal_quarter: int | None  # 1 to 4 for a quarter, 0 for a year or an older quarterly row (see the module text)
    date: dt.date
    reported_currency: str | None


class FinancialGrowth(_Period):
    """The growth rates of one ticker for one period, against the period before. date is the end of the period."""

    revenue_growth: Decimal | None
    gross_profit_growth: Decimal | None
    ebit_growth: Decimal | None
    operating_income_growth: Decimal | None
    net_income_growth: Decimal | None
    eps_growth: Decimal | None
    eps_diluted_growth: Decimal | None
    weighted_average_shares_growth: Decimal | None
    dividends_per_share_growth: Decimal | None
    operating_cash_flow_growth: Decimal | None
    free_cash_flow_growth: Decimal | None
    receivables_growth: Decimal | None
    inventory_growth: Decimal | None
    asset_growth: Decimal | None
    book_value_per_share_growth: Decimal | None
    debt_growth: Decimal | None
    rd_expense_growth: Decimal | None
    sga_expenses_growth: Decimal | None
    ebitda_growth: Decimal | None
    ten_y_revenue_growth_per_share: Decimal | None
    five_y_revenue_growth_per_share: Decimal | None
    three_y_revenue_growth_per_share: Decimal | None
    ten_y_operating_cf_growth_per_share: Decimal | None
    five_y_operating_cf_growth_per_share: Decimal | None
    three_y_operating_cf_growth_per_share: Decimal | None
    ten_y_net_income_growth_per_share: Decimal | None
    five_y_net_income_growth_per_share: Decimal | None
    three_y_net_income_growth_per_share: Decimal | None
    ten_y_shareholders_equity_growth_per_share: Decimal | None
    five_y_shareholders_equity_growth_per_share: Decimal | None
    three_y_shareholders_equity_growth_per_share: Decimal | None
    ten_y_dividend_per_share_growth_per_share: Decimal | None
    five_y_dividend_per_share_growth_per_share: Decimal | None
    three_y_dividend_per_share_growth_per_share: Decimal | None


class OwnerEarnings(_Period):
    """The owner earnings of one ticker for one period. date is the end of the period."""

    owners_earnings: Decimal | None
    owners_earnings_per_share: Decimal | None
    growth_capex: Decimal | None
    maintenance_capex: Decimal | None
    average_ppe: Decimal | None
    quote: str | None = None  # None: the stored amounts, in reported_currency
    quote_date: dt.date | None = None


# average_ppe is not an amount for most rows (see the module text).
_AMOUNTS = _fxconv.Amounts(("owners_earnings", "owners_earnings_per_share", "growth_capex", "maintenance_capex"))


def _sql(table: str, model: type[_Row]) -> str:
    # The table and the columns (the model's fields) are constants. Each table has a unique index on
    # (ticker, period, fiscal_year, fiscal_quarter).
    columns = ", ".join(f for f in model.model_fields if f not in _fxconv.ADDED)
    return (f"SELECT {columns} FROM fundamentals.{table}"  # noqa: S608 - constants only
            " WHERE ticker = $1 AND period = $2 ORDER BY fiscal_year, fiscal_quarter")


_GROWTH_SQL = _sql("financial_growth", FinancialGrowth)
_OWNER_SQL = _sql("owner_earnings", OwnerEarnings)


async def _rows(sql: str, ticker: str, period: str, kind: str) -> list[dict]:
    symbol = _ticker(ticker) or ""
    rows = await _read(sql, symbol, period) if symbol else []
    if not rows:
        raise ValueError(f"{ticker!r} has no stored {kind}")
    return rows


async def financial_growth(ticker: str, period: Period = "annual") -> list[FinancialGrowth]:
    """The growth rates of ticker, oldest fiscal year first. Source: FMP, via fundamentals.financial_growth.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". period is "annual" (default) or "quarterly":
    a quarterly row is one fiscal quarter (fiscal_quarter 1 to 4), or an older row with fiscal_quarter 0 (see the
    module text). A ticker with no stored row for the
    period, or another period, raises ValueError.
    """
    if period not in PERIODS:
        raise ValueError(f"period must be one of {', '.join(PERIODS)}, not {period!r}")
    return [FinancialGrowth(**r) for r in await _rows(_GROWTH_SQL, ticker, period, f"{period} growth rates")]


async def owner_earnings(ticker: str, quote: str | None = None) -> list[OwnerEarnings]:
    """The owner earnings of ticker, oldest fiscal year first. Source: FMP, via fundamentals.owner_earnings.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". All rows are quarterly: one fiscal quarter
    (fiscal_quarter 1 to 4), or an older row with fiscal_quarter 0 (see the module text). A ticker with no stored row
    raises ValueError.
    quote is None (the stored amounts) or a currency that forex() can price, such as "EUR": the amounts are then in
    quote (see the module text). Another quote raises ValueError before the read.
    """
    quote = await _fxconv.check_quote(quote, "amounts")
    rows = await _rows(_OWNER_SQL, ticker, "quarterly", "owner earnings")
    if quote is not None:
        rows = await _fxconv.in_quote(rows, quote, _AMOUNTS, f"owner earnings of {rows[0]['ticker']}")
    return [OwnerEarnings(**r) for r in rows]
