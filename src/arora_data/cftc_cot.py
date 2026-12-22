"""Futures positions by trader group each week, from the CFTC Commitments of Traders (COT) report. Source: U.S.
Commodity Futures Trading Commission (CFTC), Commitments of Traders, via panels.snapshots (provider "cftc").

CFTC data is a work of the US Government and is in the public domain. The CFTC web policy asks for an acknowledgement
of the CFTC as the source: "Source: U.S. CFTC Commitments of Traders". arora_data has no affiliation with the CFTC, and
the CFTC does not endorse it.

The contracts are the contracts that panels.snapshots holds. The main repo's CFTC job writes them. Each call reads the
table, thus a contract that the main repo adds needs no change here. cftc_cot_series() gives the dataset, first and
latest report dates and stale flag of each contract.

The datasets on 2026-12-20 (Coverage main_cftc_cot_proof.md). A "_futures" dataset is the futures-only report, and a
"_combined" dataset is the futures-and-options combined report:
- "cot_legacy_futures" from 1986-01-15, 971 contracts, and "cot_legacy_combined" from 2026-06-16, 444 contracts: the
  legacy report. The groups are "commercial", "noncommercial", "nonreportable" and "total".
- "cot_disaggregated_futures" from 2006-06-13, 666 contracts, and "cot_disaggregated_combined" from 2026-06-16, 332
  contracts: the disaggregated report. The groups are "producer_merchant", "swap_dealer", "managed_money",
  "other_reportable", "total_reportable", "nonreportable" and "total".
- "cot_tff_futures" (110 contracts) and "cot_tff_combined" (112), both from 2026-06-16: the Traders in Financial Futures
  (TFF) report. The groups are "dealer", "asset_manager", "leveraged_funds", "other_reportable", "total_reportable",
  "nonreportable" and "total".
The combined and TFF datasets start on 2026-06-16 (the weekly 180-day read); their older history is not held.

A contract is its CFTC contract market code, for example "001602" (CBOT wheat) or "067651" (NYMEX WTI crude oil). The
names, units and commodity of each code are in cftc_contracts() (panels.cftc_contracts). A code can be in up to 4
datasets (for example "001602" is in the legacy and disaggregated reports, futures only and combined): then give
dataset=.

The functions give the rows as the table stores them, with these rules:
- One row for each report date and trader group. long, short and spread are the open positions of the group. The
  "total" group has open_interest (all the open contracts), and in the legacy report also rept_long (the long
  positions of all the reportable traders). A field that a group does not have is None. The table also holds the
  number of traders and the concentration ratios (the 4 and 8 largest traders), but the functions do not give them.
- The values are numbers of contracts, with one exception: to 2010-04-27, the grain rows under 12 old legacy codes
  (3,579 CFTC report rows, for example "001601", CBOT wheat to 1997) and the disaggregated "005603" (175) are in
  thousand bushels. The table does not hold the units, thus the functions cannot mark these rows.
- The date is the report date: the date of the positions. For many years it was a Tuesday, and the CFTC published the
  report on the Friday after, at 15:30 ET, or on the Monday after a federal holiday. Since 2026-12-14 the table has 2
  report dates each week (the data of Monday and of Wednesday). Before 1992-09-30 the report was semi-monthly, and the
  CFTC says that its mid-month data can have errors that it cannot correct.
- stale is True when today (US/Eastern) is more than 365 days after the latest report date: the contract has no report
  for a year (Control decision of 2026-12-20). A shorter window hides live contracts: 310 of 1,844 contracts came back
  after a gap of more than 21 days, up to 518 days (QA, 2026-12-20). On prod, 839 contracts are stale by this rule.
- cftc_cot() does not serve a stale contract (operator decision of 2026-12-20). For a stale contract it gives no rows
  and one UserWarning, for example "001601: stale: last value 1997-12-30; not served". The table keeps the rows.
  cftc_cot_series() still gives each contract with its stale flag.
- The main repo reads the latest 180 days again each week, thus a revision in that window replaces the earlier value.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from arora_data import _readers
from arora_data._db import connection, fetch
from arora_data.catalog import _Row
from arora_data.dates import today_et

# A skip scan on the primary key: the recursive part finds each (dataset, contract) with one index probe, and each
# report has a "total" row, thus 2 more probes give the first and latest report dates. A GROUP BY over the 2.5M CFTC
# rows takes about 4 s, near the 5 s statement timeout of _db; this takes about 1 s.
_SERIES_SQL = """
WITH RECURSIVE pairs AS (
  (SELECT dataset, entity_id FROM panels.snapshots WHERE provider = 'cftc' ORDER BY dataset, entity_id LIMIT 1)
  UNION ALL
  SELECT n.dataset, n.entity_id FROM pairs p, LATERAL (
    SELECT dataset, entity_id FROM panels.snapshots
     WHERE provider = 'cftc' AND (dataset, entity_id) > (p.dataset, p.entity_id)
     ORDER BY dataset, entity_id LIMIT 1) n)
SELECT p.dataset, p.entity_id AS contract,
       (SELECT min(as_of_date) FROM panels.snapshots s WHERE s.provider = 'cftc' AND s.dataset = p.dataset
           AND s.entity_id = p.entity_id AND s.component_id = 'total') AS first_date,
       (SELECT max(as_of_date) FROM panels.snapshots s WHERE s.provider = 'cftc' AND s.dataset = p.dataset
           AND s.entity_id = p.entity_id AND s.component_id = 'total') AS latest_date
  FROM pairs p
 ORDER BY p.dataset, p.entity_id
"""

# The measures are JSON text: the casts to numeric give Decimal, never float.
_VALUES_SQL = """
SELECT as_of_date AS date, component_id AS "group",
       (measures->>'long')::numeric AS long, (measures->>'short')::numeric AS short,
       (measures->>'spread')::numeric AS spread, (measures->>'open_interest')::numeric AS open_interest,
       (measures->>'rept_long')::numeric AS rept_long
  FROM panels.snapshots
 WHERE provider = 'cftc' AND dataset = $1 AND entity_id = $2 AND as_of_date >= $3 AND as_of_date <= $4
 ORDER BY as_of_date, component_id
"""

_STALE_DAYS = 365  # no report for a year: a contract that comes back after a gap stays served


class CftcCotSeries(_Row):
    """One CFTC contract of one COT dataset, with its report dates and whether its latest report is old."""

    dataset: str
    contract: str
    first_date: dt.date
    latest_date: dt.date
    stale: bool


class CftcCotPosition(_Row):
    """The positions of one trader group in one contract on one report date, in contracts."""

    contract: str
    dataset: str
    date: dt.date
    group: str
    long: Decimal | None
    short: Decimal | None
    spread: Decimal | None
    open_interest: Decimal | None
    rept_long: Decimal | None


async def _stored() -> list[dict]:
    async with connection() as conn:
        return [dict(r) for r in await fetch(conn, _SERIES_SQL)]


async def _positions(dataset: str, contract: str, start: dt.date, end: dt.date) -> list[dict]:
    async with connection() as conn:
        return [dict(r) for r in await fetch(conn, _VALUES_SQL, dataset, contract, start, end)]


async def cftc_cot_series(dataset: str | None = None) -> list[CftcCotSeries]:
    """Each CFTC contract by dataset and code, with its first and latest report dates and stale flag.
    Source: U.S. CFTC Commitments of Traders, via panels.snapshots.

    dataset (for example "cot_legacy_futures") keeps only the contracts of that dataset. A dataset that the table does
    not have raises ValueError.
    """
    today = today_et()
    stored = [CftcCotSeries(**r, stale=(today - r["latest_date"]).days > _STALE_DAYS) for r in await _stored()]
    if dataset is None:
        return stored
    known = sorted({s.dataset for s in stored})
    if dataset not in known:
        raise ValueError(f"{dataset!r} is not a stored CFTC dataset: use one of {', '.join(known)}")
    return [s for s in stored if s.dataset == dataset]


async def cftc_cot(contract: str, start: dt.date, end: dt.date | None = None,
                   dataset: str | None = None) -> list[CftcCotPosition]:
    """The positions of each trader group in one contract from start to end (default: today in US/Eastern), oldest
    first. Source: U.S. CFTC Commitments of Traders.

    contract is a CFTC contract market code from cftc_cot_series(), for example "001602" (any case and spacing).
    dataset (for example "cot_disaggregated_futures") picks the report when the code is in more than one dataset. An
    unknown code, or a code of more than one dataset without dataset, raises ValueError. A stale contract gives no rows
    and one UserWarning that names the contract and its latest report date. The table keeps the rows.
    """
    end = end or today_et()
    _readers._check_range(start, end)
    key = contract.strip().upper() if isinstance(contract, str) else None
    found = [s for s in await cftc_cot_series(dataset) if s.contract == key]
    if not found:
        raise ValueError(f"{contract!r} is not a stored CFTC contract code: use a code from cftc_cot_series(), "
                         "such as 001602")
    if len(found) > 1:
        raise ValueError(f"{contract!r} is a contract of {len(found)} datasets: give dataset=, one of "
                         f"{', '.join(s.dataset for s in found)}")
    picked = found[0]
    if picked.stale:
        return _readers._hidden(picked.contract, picked.latest_date, "stale")
    rows = await _positions(picked.dataset, picked.contract, start, end)
    return [CftcCotPosition(contract=picked.contract, dataset=picked.dataset, **r) for r in rows]
