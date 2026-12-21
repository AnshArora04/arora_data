"""The standardized financial statements of a company: the income statement, the balance sheet and the cash flow
statement, annual or quarterly. Source: FMP (Financial Modeling Prep, a vendor), via fundamentals.income_statements,
fundamentals.balance_sheets and fundamentals.cash_flow_statements.

FMP data is not public: do not publish the rows.

The tables on 2026-12-19 (all rows have source 'fmp'):
- income_statements: 162,655 rows of 3,690 tickers, period ends from 2005-03-31 to 2026-12-03.
- balance_sheets: 163,124 rows of 3,689 tickers, period ends from 1983-06-30 to 2026-12-03.
- cash_flow_statements: 164,518 rows of 3,680 tickers, period ends from 1995-12-31 to 2026-12-31. One row is after
  2026-12-19: HRB annual, fiscal year 2026, period end 2026-12-31, filing date 2026-02-03.
Most tickers have about 40 to 45 quarters. The most rows of one ticker for one period are 62 (income_statements),
73 (balance_sheets) and 67 (cash_flow_statements) on 2026-12-20. Each function gives the full history of the ticker.

The functions give the rows as the tables store them, oldest period end first, with these rules:
- The amounts are in reported_currency (USD for 97 % of the income statements; also CAD, CNY, EUR and 15 more).
- fiscal_quarter is 1 to 4 for a quarterly row. For an annual row it is 0 in income_statements and None in the other
  two tables.
- The fiscal year of a company can end in a different calendar year. Thus join the three statements on
  (period, period_end_date), not on fiscal_year.
- A ticker can have two rows with the same key: income_statements has 193 (ticker, period, period_end_date) pairs
  with two fiscal years (for example AEO annual 2016 and 2017, both on 2017-01-28), and balance_sheets has 2,849
  (ticker, period, fiscal_year, fiscal_quarter) groups with two period ends (for example ACI annual 2016 on 2017-02-25
  and 2017-02-28). cash_flow_statements has 2,948 such groups (Coverage, 2026-12-20). The functions give both rows.
- filing_date is None for 10,958 income statements.

With quote (a currency that forex() can price), every amount is in quote: the stored amount times forex(
reported_currency, quote) at the close of period_end_date, or of the latest earlier day, for at most 7 days. quote_date
names that day. A row before the first rate, or after a longer gap, keeps its row with the amounts None, and the call
gives 1 warning. The share counts (weighted_average_shs_out, shares_diluted) are not amounts and stay. A flow (revenue,
cash flow) is converted at the closing rate of the period end, not at the average rate of the period.
"""
from __future__ import annotations

import datetime as dt
import warnings
from decimal import Decimal
from typing import Literal

from arora_data import _fxconv, forex as _fx
from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

Period = Literal["annual", "quarterly"]
PERIODS: tuple[str, ...] = ("annual", "quarterly")


class _Statement(_Row):
    ticker: str
    period: str
    fiscal_year: int | None
    fiscal_quarter: int | None
    period_end_date: dt.date
    filing_date: dt.date | None
    reported_currency: str | None
    quote: str | None  # None: the stored amounts, in reported_currency
    quote_date: dt.date | None


_ADDED = ("quote", "quote_date")  # set by the functions, not stored
_SHARES = {"weighted_average_shs_out", "shares_diluted"}  # counts, not amounts: a quote does not convert them


class IncomeStatement(_Statement):
    """One income statement of one ticker and period. The amounts are in reported_currency; eps and eps_diluted are
    for each share."""

    revenue: Decimal | None
    cost_of_revenue: Decimal | None
    gross_profit: Decimal | None
    research_and_development_expenses: Decimal | None
    general_and_administrative_expenses: Decimal | None
    selling_and_marketing_expenses: Decimal | None
    selling_general_and_administrative_expenses: Decimal | None
    other_expenses: Decimal | None
    operating_expenses: Decimal | None
    cost_and_expenses: Decimal | None
    net_interest_income: Decimal | None
    interest_income: Decimal | None
    interest_expense: Decimal | None
    depreciation_and_amortization: Decimal | None
    ebitda: Decimal | None
    ebit: Decimal | None
    operating_income: Decimal | None
    non_operating_income_excluding_interest: Decimal | None
    total_other_income_expenses_net: Decimal | None
    income_before_tax: Decimal | None
    income_tax_expense: Decimal | None
    net_income_from_continuing_operations: Decimal | None
    net_income_from_discontinued_operations: Decimal | None
    other_adjustments_to_net_income: Decimal | None
    net_income_deductions: Decimal | None
    net_income: Decimal | None
    bottom_line_net_income: Decimal | None
    eps: Decimal | None
    eps_diluted: Decimal | None
    weighted_average_shs_out: Decimal | None
    shares_diluted: Decimal | None


class BalanceSheet(_Statement):
    """One balance sheet of one ticker and period end. The amounts are in reported_currency."""

    cash_and_equivalents: Decimal | None
    short_term_investments: Decimal | None
    cash_and_short_term_investments: Decimal | None
    net_receivables: Decimal | None
    accounts_receivables: Decimal | None
    other_receivables: Decimal | None
    inventory: Decimal | None
    prepaids: Decimal | None
    other_current_assets: Decimal | None
    total_current_assets: Decimal | None
    property_plant_equipment_net: Decimal | None
    goodwill: Decimal | None
    intangible_assets: Decimal | None
    goodwill_and_intangible_assets: Decimal | None
    long_term_investments: Decimal | None
    tax_assets: Decimal | None
    other_non_current_assets: Decimal | None
    total_non_current_assets: Decimal | None
    other_assets: Decimal | None
    total_assets: Decimal | None
    total_payables: Decimal | None
    account_payables: Decimal | None
    other_payables: Decimal | None
    accrued_expenses: Decimal | None
    short_term_debt: Decimal | None
    capital_lease_obligations_current: Decimal | None
    tax_payables: Decimal | None
    deferred_revenue: Decimal | None
    other_current_liabilities: Decimal | None
    total_current_liabilities: Decimal | None
    long_term_debt: Decimal | None
    deferred_revenue_non_current: Decimal | None
    deferred_tax_liabilities_non_current: Decimal | None
    other_non_current_liabilities: Decimal | None
    total_non_current_liabilities: Decimal | None
    other_liabilities: Decimal | None
    capital_lease_obligations: Decimal | None
    total_liabilities: Decimal | None
    treasury_stock: Decimal | None
    preferred_stock: Decimal | None
    common_stock: Decimal | None
    retained_earnings: Decimal | None
    additional_paid_in_capital: Decimal | None
    accumulated_other_comprehensive_income_loss: Decimal | None
    other_total_stockholders_equity: Decimal | None
    total_equity: Decimal | None
    minority_interest: Decimal | None
    total_liabilities_and_total_equity: Decimal | None
    total_investments: Decimal | None
    total_debt: Decimal | None
    net_debt: Decimal | None


class CashFlowStatement(_Statement):
    """One cash flow statement of one ticker and period. The amounts are in reported_currency."""

    net_income: Decimal | None
    depreciation_and_amortization: Decimal | None
    deferred_income_tax: Decimal | None
    stock_based_compensation: Decimal | None
    change_in_working_capital: Decimal | None
    accounts_receivables: Decimal | None
    inventory: Decimal | None
    accounts_payables: Decimal | None
    other_working_capital: Decimal | None
    other_non_cash_items: Decimal | None
    net_cash_provided_by_operating_activities: Decimal | None
    operating_cash_flow: Decimal | None
    investments_in_property_plant_and_equipment: Decimal | None
    capex: Decimal | None
    acquisitions_net: Decimal | None
    purchases_of_investments: Decimal | None
    sales_maturities_of_investments: Decimal | None
    other_investing_activities: Decimal | None
    net_cash_provided_by_investing_activities: Decimal | None
    net_debt_issuance: Decimal | None
    long_term_net_debt_issuance: Decimal | None
    short_term_net_debt_issuance: Decimal | None
    net_stock_issuance: Decimal | None
    net_common_stock_issuance: Decimal | None
    common_stock_issuance: Decimal | None
    common_stock_repurchased: Decimal | None
    net_preferred_stock_issuance: Decimal | None
    net_dividends_paid: Decimal | None
    common_dividends_paid: Decimal | None
    preferred_dividends_paid: Decimal | None
    other_financing_activities: Decimal | None
    net_cash_provided_by_financing_activities: Decimal | None
    effect_of_forex_changes_on_cash: Decimal | None
    net_change_in_cash: Decimal | None
    cash_at_beginning_of_period: Decimal | None
    cash_at_end_of_period: Decimal | None
    free_cash_flow: Decimal | None
    income_taxes_paid: Decimal | None
    interest_paid: Decimal | None



def _sql(table: str, model: type[_Statement]) -> str:
    # Each table has a unique index that starts with (ticker, period). The column names are the model's fields.
    columns = ", ".join(f for f in model.model_fields if f not in _ADDED)
    return (f"SELECT {columns} FROM {table} WHERE ticker = $1 AND period = $2"  # noqa: S608 - constants only
            " ORDER BY period_end_date, fiscal_year, fiscal_quarter")


_INCOME_SQL = _sql("fundamentals.income_statements", IncomeStatement)
_BALANCE_SQL = _sql("fundamentals.balance_sheets", BalanceSheet)
_CASH_FLOW_SQL = _sql("fundamentals.cash_flow_statements", CashFlowStatement)


_READ: dict[type[_Statement], tuple[str, str]] = {IncomeStatement: (_INCOME_SQL, "income statements"),
                                                   BalanceSheet: (_BALANCE_SQL, "balance sheets"),
                                                   CashFlowStatement: (_CASH_FLOW_SQL, "cash flow statements")}


async def _rows(model: type[_Statement], ticker: str, period: str, quote: str | None) -> list[dict]:
    sql, kind = _READ[model]
    if period not in PERIODS:
        raise ValueError(f"period must be one of {', '.join(PERIODS)}, not {period!r}")
    if quote is not None:
        quote = quote.strip().upper() if isinstance(quote, str) else quote
        # forex first, so a bad quote raises before the statement read.
        if not isinstance(quote, str) or quote not in _fx._currencies(await _fx._stored()):
            raise ValueError(f"quote {quote!r}: use a currency that forex() can price, or None for the stored amounts")
    symbol = _ticker(ticker) or ""
    rows = await _read(sql, symbol, period) if symbol else []
    if not rows:
        raise ValueError(f"{ticker!r} has no stored {period} {kind}")
    if quote is None:
        return [{**r, "quote": None, "quote_date": None} for r in rows]
    return await _in_quote(rows, model, f"{kind} of {symbol}", quote)


async def _in_quote(rows: list[dict], model: type[_Statement], what: str, quote: str) -> list[dict]:
    """rows with every amount in quote at the rate of the period end (see the module text)."""
    if missing := sum(r["reported_currency"] is None for r in rows):
        raise ValueError(f"{missing} {what} have no reported_currency: leave quote out")
    money = [f for f, info in model.model_fields.items() if info.annotation == Decimal | None and f not in _SHARES]
    ends = [r["period_end_date"] for r in rows]
    fx = await _fxconv.read_rates({r["reported_currency"] for r in rows}, quote, min(ends), max(ends))
    rate = {currency: _fxconv.rates(bars) for currency, bars in fx.items()}
    out, early = [], 0
    for r in rows:
        if r["reported_currency"] == quote:
            out.append({**r, "quote": quote, "quote_date": None})
            continue
        got = rate[r["reported_currency"]](r["period_end_date"])
        if got is None:  # before the first rate, or after a gap of more than 7 days: the row stays, with no amounts
            early += 1
            out.append({**r, **dict.fromkeys(money), "quote": quote, "quote_date": None})
            continue
        _, close, day = got
        out.append({**r, **{f: None if r[f] is None else _fxconv.times(r[f], close) for f in money}, "quote": quote,
                    "quote_date": day})
    if early:
        warnings.warn(f"{early} {what} have no {quote} rate in the {_fxconv.MAX_CARRY.days} days up to their period "
                      "end: their amounts are None", stacklevel=4)
    return out


async def income_statements(ticker: str, period: Period = "annual", quote: str | None = None) -> list[IncomeStatement]:
    """The income statements of ticker, oldest period end first. Source: FMP, via fundamentals.income_statements.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". period is "annual" (default) or "quarterly".
    quote is None (the stored amounts) or a currency that forex() can price, such as "EUR": see the module text. A
    ticker with no stored statement for the period, or another period, raises ValueError.
    """
    return [IncomeStatement(**r) for r in await _rows(IncomeStatement, ticker, period, quote)]


async def balance_sheets(ticker: str, period: Period = "annual", quote: str | None = None) -> list[BalanceSheet]:
    """The balance sheets of ticker, oldest period end first. Source: FMP, via fundamentals.balance_sheets.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". period is "annual" (default) or "quarterly".
    quote is None (the stored amounts) or a currency that forex() can price, such as "EUR": see the module text. A
    ticker with no stored balance sheet for the period, or another period, raises ValueError.
    """
    return [BalanceSheet(**r) for r in await _rows(BalanceSheet, ticker, period, quote)]


async def cash_flow_statements(ticker: str, period: Period = "annual", quote: str | None = None
                               ) -> list[CashFlowStatement]:
    """The cash flow statements of ticker, oldest period end first. Source: FMP, via fundamentals.cash_flow_statements.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". period is "annual" (default) or "quarterly".
    quote is None (the stored amounts) or a currency that forex() can price, such as "EUR": see the module text. A
    ticker with no stored statement for the period, or another period, raises ValueError.
    """
    return [CashFlowStatement(**r) for r in await _rows(CashFlowStatement, ticker, period, quote)]
