"""Blocking versions of the async functions, for notebooks and scripts. No SQL lives here."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from functools import wraps
from typing import ParamSpec, TypeVar

from arora_data import _db, _sec, bea as _bea, bls as _bls, catalog, commodities as _commodities, country_risk_premium as _country_risk_premium, crypto as _crypto, damodaran_editions as _damodaran_editions, eia as _eia, equity_risk_premium as _equity_risk_premium, forex as _forex, fred as _fred, index as _index, nyfed as _nyfed, ofr as _ofr, series, sovereign_rating as _sovereign_rating, sovereign_spread as _sovereign_spread, treasury as _treasury, treasury_curve as _treasury_curve, treasury_fiscal as _treasury_fiscal, usda as _usda, dbnomics as _dbnomics, census as _census, ici as _ici, cftc_cot as _cftc_cot, filings as _filings, events as _events, holdings as _holdings, ownership as _ownership, industry as _industry, insider as _insider, facts as _facts, current as _current, sections as _sections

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
treasury = _sync(_treasury.treasury)
treasury_curve = _sync(_treasury_curve.treasury_curve)
fred = _sync(_fred.fred)
fred_series = _sync(_fred.fred_series)
bls = _sync(_bls.bls)
bls_series = _sync(_bls.bls_series)
bea = _sync(_bea.bea)
bea_series = _sync(_bea.bea_series)
nyfed = _sync(_nyfed.nyfed)
nyfed_series = _sync(_nyfed.nyfed_series)
treasury_fiscal = _sync(_treasury_fiscal.treasury_fiscal)
treasury_fiscal_series = _sync(_treasury_fiscal.treasury_fiscal_series)
ofr = _sync(_ofr.ofr)
ofr_series = _sync(_ofr.ofr_series)
eia = _sync(_eia.eia)
eia_series = _sync(_eia.eia_series)
usda = _sync(_usda.usda)
usda_series = _sync(_usda.usda_series)
dbnomics = _sync(_dbnomics.dbnomics)
dbnomics_series = _sync(_dbnomics.dbnomics_series)
census = _sync(_census.census)
census_series = _sync(_census.census_series)
ici = _sync(_ici.ici)
ici_series = _sync(_ici.ici_series)
cftc_cot = _sync(_cftc_cot.cftc_cot)
cftc_cot_series = _sync(_cftc_cot.cftc_cot_series)
filings = _sync(_filings.filings)
filings_series = _sync(_filings.filings_series)
events = _sync(_events.events)
events_series = _sync(_events.events_series)
damodaran_editions = _sync(_damodaran_editions.damodaran_editions)
sovereign_rating = _sync(_sovereign_rating.sovereign_rating)
sovereign_spread = _sync(_sovereign_spread.sovereign_spread)
country_risk_premium = _sync(_country_risk_premium.country_risk_premium)
equity_risk_premium = _sync(_equity_risk_premium.equity_risk_premium)
fund_holdings = _sync(_holdings.fund_holdings)
fund_holdings_series = _sync(_holdings.fund_holdings_series)
etf_holdings = _sync(_holdings.etf_holdings)
etf_holdings_series = _sync(_holdings.etf_holdings_series)
institutional_holdings = _sync(_ownership.institutional_holdings)
institutional_holdings_series = _sync(_ownership.institutional_holdings_series)
industry = _sync(_industry.industry)
industries = _sync(_industry.industries)
insider_trades = _sync(_insider.insider_trades)
company_facts = _sync(_facts.company_facts)
current_reports = _sync(_current.current_reports)
report_sections = _sync(_sections.report_sections)
# Not async: they only read or remove the local SEC cache folder.
clear_sec_cache = _sec.clear_sec_cache
sec_cache_info = _sec.sec_cache_info
