"""The standardized financial statements of a company: the income statement, the balance sheet and the cash flow
statement, annual or quarterly. Source: FMP (Financial Modeling Prep, a vendor), via fundamentals.income_statements,
fundamentals.balance_sheets and fundamentals.cash_flow_statements.

FMP data is not public: do not publish the rows.

The tables on 2026-12-28 (all rows have source 'fmp'), after the load of the full FMP history on 2026-12-25:
- income_statements: 74,836 annual rows of 3,692 tickers and 288,569 quarterly rows of 3,709 tickers, period ends from
  1983-07-31 to 2026-12-03.
- balance_sheets: 73,512 annual rows of 3,692 tickers and 274,042 quarterly rows of 3,711 tickers, period ends from
  1983-06-30 to 2026-12-03.
- cash_flow_statements: 71,735 annual rows of 3,686 tickers and 272,827 quarterly rows of 3,695 tickers, period ends
  from 1983-12-31 to 2026-12-31.
The first year is different for each ticker: half of the tickers have 17 annual rows or more, and about 60 quarterly
rows or more. The most rows of one ticker are 44 annual and 166 quarterly. Each function gives the full history of the
ticker.

The functions give the rows as the tables store them, oldest period end first, with these rules:
- The amounts are in reported_currency (USD for 98 % of the income statements; also CAD, CNY, EUR and 15 more).
- fiscal_quarter is 1 to 4 for a quarterly row. For an annual row it is 0 in income_statements and None in the other
  two tables.
- The fiscal year of a company can end in a different calendar year. Thus join the three statements on
  (period, period_end_date), not on fiscal_year.
- A ticker can have two rows with the same key: income_statements has 20 (ticker, period, period_end_date) groups with
  two fiscal years, and balance_sheets has 144 (ticker, period, fiscal_year, fiscal_quarter) groups with two period
  ends. cash_flow_statements has 115 such groups (2026-12-28). The functions give both rows.
- A period can have an income statement and no balance sheet (17,228 rows) or no cash flow statement (19,787 rows),
  mostly before 1995. A join on (period, period_end_date) loses these rows.
- net_income of a cash flow statement can differ from the income statement: 65,195 of 343,600 periods differ by more
  than 1 % of the larger value (2026-12-28). In 45,009 of them it is the net income with the part of the minority
  owners: it equals the income before tax minus the tax (with or without the discontinued operations), the income from
  continuing and discontinued operations together, or the item ProfitLoss of the statement as reported. 17,151 have no
  known reason, and the others have another reason.
- filing_date is None for 6,840 income statements (2026-12-28). It is before period_end_date in 317 income statements, 307
  balance sheets and 320 cash flow statements: in these rows one of the 2 dates is wrong at FMP. Thus a period end can be
  later than the day of the read.
- The tables do not store 2 FMP fields of the income statement and of the cash flow statement (the SEC company number
  and the time when SEC accepted the filing), and 4 of the balance sheet (the same 2, the long-term leases, and the
  equity with the minority interest, which is total_equity + minority_interest).
- capex, dividends and share purchases are cash out: they are negative in nearly all cash flow statements.

With quote (a currency that forex() can price), every amount is in quote: the stored amount times forex(
reported_currency, quote) at the close of period_end_date, or of the latest earlier day, for at most 7 days. quote_date
names that day. A row before the first rate (for example before 1999 for EUR), or after a longer gap, keeps its row with
the amounts None, and the call gives 1 warning. The share counts (weighted_average_shs_out, shares_diluted) are not
amounts and stay. A flow (revenue, cash flow) is converted at the closing rate of the period end, not at the average
rate of the period.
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
    columns = ", ".join(f for f in model.model_fields if f not in _fxconv.ADDED)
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
    quote = await _fxconv.check_quote(quote, "amounts")  # first, so a bad quote raises before the statement read
    symbol = _ticker(ticker) or ""
    rows = await _read(sql, symbol, period) if symbol else []
    if not rows:
        raise ValueError(f"{ticker!r} has no stored {period} {kind}")
    if quote is None:
        return [{**r, "quote": None, "quote_date": None} for r in rows]
    money = [f for f, info in model.model_fields.items() if info.annotation == Decimal | None and f not in _SHARES]
    amounts = _fxconv.Amounts(money, day="period_end_date", until="period end")
    return await _fxconv.in_quote(rows, quote, amounts, f"{kind} of {symbol}", stacklevel=4)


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
