"""Blocking versions of the async functions, for notebooks and scripts. No SQL lives here."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from functools import wraps
from typing import ParamSpec, TypeVar

from arora_data import _db
from arora_data import _sec
from arora_data import catalog
from arora_data import series
from arora_data import actively_trading as _actively_trading
from arora_data import as_reported as _as_reported
from arora_data import usa_bea as _bea
from arora_data import usa_beneficial_ownership as _beneficial_ownership
from arora_data import usa_bls as _bls
from arora_data import calendars as _calendars
from arora_data import usa_census as _census
from arora_data import cftc_contracts as _cftc_contracts
from arora_data import cftc_cot as _cftc_cot
from arora_data import commodities as _commodities
from arora_data import usa_company_notes as _company_notes
from arora_data import congress as _congress
from arora_data import consensus as _consensus
from arora_data import country_risk_premium as _country_risk_premium
from arora_data import crypto as _crypto
from arora_data import current as _current
from arora_data import cusip as _cusip
from arora_data import damodaran_editions as _damodaran_editions
from arora_data import dbnomics as _dbnomics
from arora_data import dcf as _dcf
from arora_data import delisted as _delisted
from arora_data import dividends as _dividends
from arora_data import usa_eia as _eia
from arora_data import employee_counts as _employee_counts
from arora_data import enterprise_values as _enterprise_values
from arora_data import equity_risk_premium as _equity_risk_premium
from arora_data import etf_list as _etf_list
from arora_data import usa_events as _events
from arora_data import usa_executive_compensation as _executive_compensation
from arora_data import filing_numbers as _filing_numbers
from arora_data import usa_filings as _filings
from arora_data import financial_scores as _financial_scores
from arora_data import fmp_insider as _fmp_insider
from arora_data import forex as _forex
from arora_data import fred as _fred
from arora_data import grades as _grades
from arora_data import growth as _growth
from arora_data import holdings as _holdings
from arora_data import usa_ici as _ici
from arora_data import index as _index
from arora_data import index_constituents as _index_constituents
from arora_data import usa_industry as _industry
from arora_data import industry_history as _industry_history
from arora_data import insider as _insider
from arora_data import mergers as _mergers
from arora_data import news as _news
from arora_data import usa_nyfed as _nyfed
from arora_data import usa_ofr as _ofr
from arora_data import ownership as _ownership
from arora_data import peers as _peers
from arora_data import price_targets as _price_targets
from arora_data import profiles as _profiles
from arora_data import ratings as _ratings
from arora_data import ratios as _ratios
from arora_data import sections as _sections
from arora_data import sector as _sector
from arora_data import segments as _segments
from arora_data import share_float as _share_float
from arora_data import sovereign_rating as _sovereign_rating
from arora_data import sovereign_spread as _sovereign_spread
from arora_data import splits as _splits
from arora_data import statements as _statements
from arora_data import stock as _stock
from arora_data import stock_list as _stock_list
from arora_data import symbol_changes as _symbol_changes
from arora_data import transcripts as _transcripts
from arora_data import usa_treasury as _treasury
from arora_data import usa_treasury_curve as _treasury_curve
from arora_data import usa_treasury_fiscal as _treasury_fiscal
from arora_data import usa_usda as _usda
from arora_data import valuation as _valuation

P = ParamSpec("P")
T = TypeVar("T")


def _sync(fn: Callable[P, Awaitable[T]]) -> Callable[P, T]:
    async def run(*args: P.args, **kwargs: P.kwargs) -> T:
        try:
            return await fn(*args, **kwargs)
        finally:
            await _db.close_pool()

    @wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
        # A worker thread, because asyncio.run raises inside Jupyter's already-running loop.
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, run(*args, **kwargs)).result()

    return wrapper


list_schemas = _sync(catalog.list_schemas)
list_tables = _sync(catalog.list_tables)
list_columns = _sync(catalog.list_columns)
list_series = _sync(catalog.list_series)
check_fresh = _sync(series.check_fresh)
forex = _sync(_forex.forex)
commodities = _sync(_commodities.commodities)
crypto = _sync(_crypto.crypto)
index = _sync(_index.index)
usa_treasury = _sync(_treasury.usa_treasury)
usa_treasury_curve = _sync(_treasury_curve.usa_treasury_curve)
fred = _sync(_fred.fred)
fred_series = _sync(_fred.fred_series)
usa_bls = _sync(_bls.usa_bls)
usa_bls_series = _sync(_bls.usa_bls_series)
usa_bea = _sync(_bea.usa_bea)
usa_bea_series = _sync(_bea.usa_bea_series)
usa_nyfed = _sync(_nyfed.usa_nyfed)
usa_nyfed_series = _sync(_nyfed.usa_nyfed_series)
usa_treasury_fiscal = _sync(_treasury_fiscal.usa_treasury_fiscal)
usa_treasury_fiscal_series = _sync(_treasury_fiscal.usa_treasury_fiscal_series)
usa_ofr = _sync(_ofr.usa_ofr)
usa_ofr_series = _sync(_ofr.usa_ofr_series)
usa_eia = _sync(_eia.usa_eia)
usa_eia_series = _sync(_eia.usa_eia_series)
usa_usda = _sync(_usda.usa_usda)
usa_usda_series = _sync(_usda.usa_usda_series)
dbnomics = _sync(_dbnomics.dbnomics)
dbnomics_series = _sync(_dbnomics.dbnomics_series)
usa_census = _sync(_census.usa_census)
usa_census_series = _sync(_census.usa_census_series)
usa_ici = _sync(_ici.usa_ici)
usa_ici_series = _sync(_ici.usa_ici_series)
cftc_cot = _sync(_cftc_cot.cftc_cot)
cftc_cot_series = _sync(_cftc_cot.cftc_cot_series)
usa_filings = _sync(_filings.usa_filings)
usa_filings_series = _sync(_filings.usa_filings_series)
usa_events = _sync(_events.usa_events)
usa_events_series = _sync(_events.usa_events_series)
damodaran_editions = _sync(_damodaran_editions.damodaran_editions)
sovereign_rating = _sync(_sovereign_rating.sovereign_rating)
sovereign_spread = _sync(_sovereign_spread.sovereign_spread)
country_risk_premium = _sync(_country_risk_premium.country_risk_premium)
equity_risk_premium = _sync(_equity_risk_premium.equity_risk_premium)
usa_fund_holdings = _sync(_holdings.usa_fund_holdings)
usa_fund_holdings_series = _sync(_holdings.usa_fund_holdings_series)
usa_etf_holdings = _sync(_holdings.usa_etf_holdings)
usa_etf_holdings_series = _sync(_holdings.usa_etf_holdings_series)
usa_institutional_holdings = _sync(_ownership.usa_institutional_holdings)
usa_institutional_holdings_series = _sync(_ownership.usa_institutional_holdings_series)
usa_industry = _sync(_industry.usa_industry)
usa_industries = _sync(_industry.usa_industries)
usa_insider_trades = _sync(_insider.usa_insider_trades)
usa_filing_numbers = _sync(_filing_numbers.usa_filing_numbers)
usa_current_reports = _sync(_current.usa_current_reports)
usa_report_sections = _sync(_sections.usa_report_sections)
stock = _sync(_stock.stock)
dividends = _sync(_dividends.dividends)
splits = _sync(_splits.splits)
sector_pe = _sync(_sector.sector_pe)
sector_performance = _sync(_sector.sector_performance)
valuation = _sync(_valuation.valuation)
enterprise_values = _sync(_enterprise_values.enterprise_values)
income_statements = _sync(_statements.income_statements)
balance_sheets = _sync(_statements.balance_sheets)
cash_flow_statements = _sync(_statements.cash_flow_statements)
usa_statements_as_reported = _sync(_as_reported.usa_statements_as_reported)
financial_ratios = _sync(_ratios.financial_ratios)
financial_ratios_ttm = _sync(_ratios.financial_ratios_ttm)
key_metrics = _sync(_ratios.key_metrics)
key_metrics_ttm = _sync(_ratios.key_metrics_ttm)
financial_growth = _sync(_growth.financial_growth)
owner_earnings = _sync(_growth.owner_earnings)
revenue_segments = _sync(_segments.revenue_segments)
actively_trading = _sync(_actively_trading.actively_trading)
usa_company_notes = _sync(_company_notes.usa_company_notes)
company_profiles = _sync(_profiles.company_profiles)
dcf_valuations = _sync(_dcf.dcf_valuations)
delisted_companies = _sync(_delisted.delisted_companies)
employee_counts = _sync(_employee_counts.employee_counts)
etf_list = _sync(_etf_list.etf_list)
usa_executive_compensation = _sync(_executive_compensation.usa_executive_compensation)
financial_scores = _sync(_financial_scores.financial_scores)
index_constituents = _sync(_index_constituents.index_constituents)
usa_mergers_acquisitions = _sync(_mergers.usa_mergers_acquisitions)
share_float = _sync(_share_float.share_float)
stock_list = _sync(_stock_list.stock_list)
stock_peers = _sync(_peers.stock_peers)
symbol_changes = _sync(_symbol_changes.symbol_changes)
consensus_estimates = _sync(_consensus.consensus_estimates)
earnings_surprises = _sync(_consensus.earnings_surprises)
analyst_grades = _sync(_grades.analyst_grades)
grades_consensus = _sync(_grades.grades_consensus)
grades_historical = _sync(_grades.grades_historical)
price_target_consensus = _sync(_price_targets.price_target_consensus)
price_target_summary = _sync(_price_targets.price_target_summary)
financial_ratings = _sync(_ratings.financial_ratings)
usa_beneficial_ownership = _sync(_beneficial_ownership.usa_beneficial_ownership)
usa_congress_trades = _sync(_congress.usa_congress_trades)
usa_fmp_insider_trades = _sync(_fmp_insider.usa_fmp_insider_trades)
cusip_tickers = _sync(_cusip.cusip_tickers)
transcripts = _sync(_transcripts.transcripts)
transcripts_series = _sync(_transcripts.transcripts_series)
news = _sync(_news.news)
industry_pe_history = _sync(_industry_history.industry_pe_history)
industry_performance_history = _sync(_industry_history.industry_performance_history)
earnings_calendar = _sync(_calendars.earnings_calendar)
dividends_calendar = _sync(_calendars.dividends_calendar)
splits_calendar = _sync(_calendars.splits_calendar)
ipos_calendar = _sync(_calendars.ipos_calendar)
cftc_contracts = _sync(_cftc_contracts.cftc_contracts)
# Not async: they only read or remove the local SEC cache folder.
clear_sec_cache = _sec.clear_sec_cache
sec_cache_info = _sec.sec_cache_info
