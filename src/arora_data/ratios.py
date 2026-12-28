"""The ratios and key metrics of a company from FMP (Financial Modeling Prep, a vendor): for each fiscal year, and the
trailing twelve months (TTM) of each week. Source: FMP, via fundamentals.financial_ratios, financial_ratios_ttm,
key_metrics and key_metrics_ttm.

FMP data is not public: do not publish the rows.

The tables (all rows have source 'fmp'):
- financial_ratios and key_metrics on 2026-12-28: about 75,000 annual rows each, of 3,694 tickers, fiscal years 1983 to
  2027, dates (the end of the fiscal year) from 1983-07-31 to 2026-11-30. The tables also hold about 280,700 quarterly
  rows each (period "quarterly"): the functions give only the annual rows.
- financial_ratios_ttm and key_metrics_ttm on 2026-12-28: about 94,170 rows each, of 3,715 tickers, on 60 dates from
  2026-04-11 to 2026-12-26. The main repo adds a row for each ticker each week, and a ticker can have 2 rows in one
  week. From April to August, 6 weeks have no row, and more weeks have only a few tickers. Half of the tickers have 30
  rows, and the most is 33. date is the day of the read, not the end of a fiscal period. reported_currency is None in
  all rows. In key_metrics_ttm, market_cap is None in every row before 2026-10-04 (the old rows cannot be read again).

The functions give the rows as the tables store them, with these rules:
- A ratio is a fraction, not a percent: net_profit_margin 0.25 is 25 %. The amounts (for example market_cap,
  working_capital) are in reported_currency.
- The annual rows come oldest fiscal year first. A ticker can have two fiscal years on the same date (8 pairs in
  financial_ratios and 10 in key_metrics on 2026-12-28); the functions give both rows.
- The TTM rows come oldest date first.
- WARNING: for a company with a spin-off, a special dividend or a split, FMP often changed the older prices and not the
  shares. Then the market cap, the enterprise value and each ratio with a price are wrong before that event: about 3,800
  annual rows of 249 tickers (2026-12-28), some of them of 2025. For a spin-off, the market cap, the enterprise value
  and the ratios are too low, and the yields are too high. In key_metrics() the wrong values are market_cap,
  enterprise_value, the 4 ev_to_ ratios, earnings_yield and free_cash_flow_yield; in financial_ratios() the 6 price_to_
  ratios (price_to_earnings_growth too) and dividend_yield.
- A row of a note, preferred share, warrant or unit has the price and the market cap of its parent company.
- enterprise_value differs by more than 1 % from enterprise_values() in 1,522 of the 74,822 rows with the same date.
- The tables do not store all the FMP fields: 8 are missing in key_metrics, 31 in financial_ratios (for example the
  values for each share and the effective tax rate), 24 in key_metrics_ttm and 45 in financial_ratios_ttm.
- No quote for the TTM rows: they store no currency. The ratios have no amounts to convert.

With quote (a currency that forex() can price), key_metrics() gives its 10 amounts in quote: market_cap,
enterprise_value, graham_number and graham_net_net (for each share), working_capital, invested_capital,
tangible_asset_value, net_current_asset_value, free_cash_flow_to_equity and free_cash_flow_to_firm. Each is the stored
amount times forex(reported_currency, quote) at the close of date, or of the latest earlier day, for at most 7 days;
quote_date names that day. A row already in quote stays as stored. A row with no such rate keeps its row with no
amounts, and the call gives 1 warning. The ratios and days stay as stored. The 2 free cash flows are flows: they use the
closing rate too, not the average rate of the year. Each row has a reported_currency (2026-12-28); a row with none makes
a quote raise ValueError. market_cap and enterprise_value can be in USD under another reported_currency (6 rows of 1
company on 2026-12-22). With a quote, the function finds these rows with the price of enterprise_values() on the same
date, by the same test: the 2 fields are then None, and the call gives a warning. A date with no enterprise_values() row
cannot be tested.
"""
from __future__ import annotations

import datetime as dt
import warnings
from decimal import Decimal

from arora_data import _fxconv, enterprise_values
from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row


class _Annual(_Row):
    ticker: str
    period: str
    fiscal_year: int
    date: dt.date
    reported_currency: str | None


class _Ttm(_Row):
    ticker: str
    date: dt.date
    reported_currency: str | None


class FinancialRatios(_Annual):
    """The ratios of one ticker for one fiscal year. date is the end of the fiscal year."""

    gross_profit_margin: Decimal | None
    ebit_margin: Decimal | None
    ebitda_margin: Decimal | None
    operating_profit_margin: Decimal | None
    pretax_profit_margin: Decimal | None
    net_profit_margin: Decimal | None
    receivables_turnover: Decimal | None
    payables_turnover: Decimal | None
    inventory_turnover: Decimal | None
    fixed_asset_turnover: Decimal | None
    asset_turnover: Decimal | None
    current_ratio: Decimal | None
    quick_ratio: Decimal | None
    cash_ratio: Decimal | None
    price_to_earnings: Decimal | None
    price_to_earnings_growth: Decimal | None
    price_to_book: Decimal | None
    price_to_sales: Decimal | None
    price_to_free_cash_flow: Decimal | None
    price_to_operating_cash_flow: Decimal | None
    debt_to_assets: Decimal | None
    debt_to_equity: Decimal | None
    debt_to_capital: Decimal | None
    financial_leverage: Decimal | None
    interest_coverage: Decimal | None
    operating_cash_flow_ratio: Decimal | None
    operating_cash_flow_sales_ratio: Decimal | None
    free_cash_flow_operating_cash_flow_ratio: Decimal | None
    dividend_payout_ratio: Decimal | None
    dividend_yield: Decimal | None


class FinancialRatiosTtm(_Ttm):
    """The ratios of one ticker for the trailing twelve months, as read on date."""

    gross_profit_margin: Decimal | None
    ebit_margin: Decimal | None
    ebitda_margin: Decimal | None
    operating_profit_margin: Decimal | None
    net_profit_margin: Decimal | None
    current_ratio: Decimal | None
    quick_ratio: Decimal | None
    cash_ratio: Decimal | None
    price_to_earnings: Decimal | None
    price_to_book: Decimal | None
    price_to_sales: Decimal | None
    debt_to_equity: Decimal | None
    financial_leverage: Decimal | None
    operating_cash_flow_sales_ratio: Decimal | None
    dividend_payout_ratio: Decimal | None
    dividend_yield: Decimal | None


class KeyMetrics(_Annual):
    """The key metrics of one ticker for one fiscal year. date is the end of the fiscal year."""

    market_cap: Decimal | None
    enterprise_value: Decimal | None
    ev_to_sales: Decimal | None
    ev_to_operating_cash_flow: Decimal | None
    ev_to_free_cash_flow: Decimal | None
    ev_to_ebitda: Decimal | None
    net_debt_to_ebitda: Decimal | None
    current_ratio: Decimal | None
    income_quality: Decimal | None
    graham_number: Decimal | None
    graham_net_net: Decimal | None
    working_capital: Decimal | None
    invested_capital: Decimal | None
    return_on_assets: Decimal | None
    return_on_equity: Decimal | None
    return_on_invested_capital: Decimal | None
    return_on_capital_employed: Decimal | None
    earnings_yield: Decimal | None
    free_cash_flow_yield: Decimal | None
    capex_to_operating_cash_flow: Decimal | None
    capex_to_revenue: Decimal | None
    capex_to_depreciation: Decimal | None
    sga_to_revenue: Decimal | None
    rd_to_revenue: Decimal | None
    stock_based_compensation_to_revenue: Decimal | None
    tangible_asset_value: Decimal | None
    net_current_asset_value: Decimal | None
    days_of_sales_outstanding: Decimal | None
    days_of_payables_outstanding: Decimal | None
    days_of_inventory_outstanding: Decimal | None
    operating_cycle: Decimal | None
    cash_conversion_cycle: Decimal | None
    free_cash_flow_to_equity: Decimal | None
    free_cash_flow_to_firm: Decimal | None
    quote: str | None = None  # None: the stored amounts, in reported_currency
    quote_date: dt.date | None = None


# The amounts of KeyMetrics; the other fields are ratios and days.
_AMOUNTS = _fxconv.Amounts((
    "market_cap", "enterprise_value", "graham_number", "graham_net_net", "working_capital", "invested_capital",
    "tangible_asset_value", "net_current_asset_value", "free_cash_flow_to_equity", "free_cash_flow_to_firm"))


class KeyMetricsTtm(_Ttm):
    """The key metrics of one ticker for the trailing twelve months, as read on date."""

    market_cap: Decimal | None
    enterprise_value: Decimal | None
    ev_to_sales: Decimal | None
    ev_to_operating_cash_flow: Decimal | None
    ev_to_free_cash_flow: Decimal | None
    ev_to_ebitda: Decimal | None
    net_debt_to_ebitda: Decimal | None
    current_ratio: Decimal | None
    income_quality: Decimal | None
    return_on_assets: Decimal | None
    return_on_equity: Decimal | None
    return_on_invested_capital: Decimal | None
    earnings_yield: Decimal | None
    free_cash_flow_yield: Decimal | None
    capex_to_operating_cash_flow: Decimal | None
    capex_to_revenue: Decimal | None
    tangible_asset_value: Decimal | None
    net_current_asset_value: Decimal | None


def _sql(table: str, model: type[_Row], where: str, order: str) -> str:
    # The table, the columns (the model's fields) and the clauses are constants. Each table has a unique index that
    # starts with ticker.
    columns = ", ".join(f for f in model.model_fields if f not in _fxconv.ADDED)
    return f"SELECT {columns} FROM fundamentals.{table} WHERE {where} ORDER BY {order}"  # noqa: S608 - constants only


_RATIOS_SQL = _sql("financial_ratios", FinancialRatios, "ticker = $1 AND period = 'annual'", "fiscal_year")
_RATIOS_TTM_SQL = _sql("financial_ratios_ttm", FinancialRatiosTtm, "ticker = $1", "date")
_METRICS_SQL = _sql("key_metrics", KeyMetrics, "ticker = $1 AND period = 'annual'", "fiscal_year")
_METRICS_TTM_SQL = _sql("key_metrics_ttm", KeyMetricsTtm, "ticker = $1", "date")


async def _rows(sql: str, ticker: str, kind: str) -> list[dict]:
    symbol = _ticker(ticker) or ""
    rows = await _read(sql, symbol) if symbol else []
    if not rows:
        raise ValueError(f"{ticker!r} has no stored {kind}")
    return rows


async def financial_ratios(ticker: str) -> list[FinancialRatios]:
    """The ratios of ticker for each fiscal year, oldest first. Source: FMP, via fundamentals.financial_ratios.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". A ticker with no stored row raises ValueError.
    """
    return [FinancialRatios(**r) for r in await _rows(_RATIOS_SQL, ticker, "annual ratios")]


async def financial_ratios_ttm(ticker: str) -> list[FinancialRatiosTtm]:
    """The trailing twelve month ratios of ticker, one row for each week, oldest first. Source: FMP, via
    fundamentals.financial_ratios_ttm.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". A ticker with no stored row raises ValueError.
    """
    return [FinancialRatiosTtm(**r) for r in await _rows(_RATIOS_TTM_SQL, ticker, "TTM ratios")]


async def key_metrics(ticker: str, quote: str | None = None) -> list[KeyMetrics]:
    """The key metrics of ticker for each fiscal year, oldest first. Source: FMP, via fundamentals.key_metrics.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". A ticker with no stored row raises ValueError.
    quote is None (the stored amounts) or a currency that forex() can price, such as "EUR": the amounts are then in
    quote, and the ratios stay (see the module text). Another quote raises ValueError before the read.
    """
    quote = await _fxconv.check_quote(quote, "amounts")
    rows = await _rows(_METRICS_SQL, ticker, "annual key metrics")
    if quote is not None:
        what = f"annual key metrics of {rows[0]['ticker']}"
        rows = await _fxconv.in_quote(rows, quote, _AMOUNTS, what)
        if usd := await _usd_dates(rows):
            rows = [{**r, "market_cap": None, "enterprise_value": None} if r["date"] in usd else r for r in rows]
            warnings.warn(f"{sum(r['date'] in usd for r in rows)} {what} have a USD price under another currency: their "
                          "market_cap and enterprise_value are None", stacklevel=2)
    return [KeyMetrics(**r) for r in rows]


async def _usd_dates(rows: list[dict]) -> set[dt.date]:
    """The dates whose enterprise_values() price is the USD close, but whose reported_currency is not USD."""
    label = {r["date"]: r["reported_currency"] for r in rows if r["reported_currency"] != "USD"}
    if not label:
        return set()
    prices = await _read(enterprise_values._CURRENCY_SQL, rows[0]["ticker"], min(label), max(label))
    return {p["date"] for p in prices if p["date"] in label
            and enterprise_values._currency(p["stock_price"], label[p["date"]], p["usd_close"]) is None}


async def key_metrics_ttm(ticker: str) -> list[KeyMetricsTtm]:
    """The trailing twelve month key metrics of ticker, one row for each week, oldest first. Source: FMP, via
    fundamentals.key_metrics_ttm.

    ticker is in the FMP form, any case and spacing: "AAPL", "brk-b". A ticker with no stored row raises ValueError.
    """
    return [KeyMetricsTtm(**r) for r in await _rows(_METRICS_TTM_SQL, ticker, "TTM key metrics")]
