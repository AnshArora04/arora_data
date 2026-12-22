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
  positions of all the reportable traders). A field that a group does not have is None.
- traders_long, traders_short and traders_spread are the numbers of traders of the group; a trader can be in more than
  one. The "total" group has traders (all the reportable traders), and in the legacy report also rept_traders_long and
  rept_traders_short. top4_ and top8_ are the parts of the open interest, in percent (12.5 is 12.5 %), that the 4 and 8
  largest traders hold, long or short: gross counts all their positions, net sets the long against the short positions
  of a trader first. Only the "total" group has them.
- The table holds the numbers of traders and the ratios only in the reports from 2026-06-16 (measured on 150 contracts,
  2026-12-22): they are None in each older report. The legacy reports give each count, also 1 to 3. The disaggregated
  and TFF reports withhold a count of 1 to 3 traders of a group: it is None, not 0 (only "total_reportable" can show
  such a count).
  The "nonreportable" group has no count in any of the 6 datasets.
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

import asyncio
import datetime as dt
from decimal import Decimal

from arora_data import _readers
from arora_data.catalog import _Row
from arora_data.dates import today_et

# Skip scans on the primary key (provider, dataset, entity_id, component_id, as_of_date): one index probe for each
# dataset and each contract, and 2 more for its first and latest "total" row (each report has one). With a cold cache
# the probes of all 2,635 contracts take 3.5 s one after the other, near the 5 s statement timeout of _db. Thus there is
# one statement for each dataset, at the same time, and cftc_cot() probes only its own contract.
# One contract: a row for each dataset, with no date where the dataset does not have the contract.
_CONTRACT_SQL = """
WITH RECURSIVE d AS (
  (SELECT dataset FROM panels.snapshots WHERE provider = 'cftc' ORDER BY dataset LIMIT 1)
  UNION ALL
  SELECT n.dataset FROM d, LATERAL (
    SELECT dataset FROM panels.snapshots WHERE provider = 'cftc' AND dataset > d.dataset ORDER BY dataset LIMIT 1) n)
SELECT d.dataset, $1::text AS contract,
       (SELECT max(as_of_date) FROM panels.snapshots s WHERE s.provider = 'cftc' AND s.dataset = d.dataset
           AND s.entity_id = $1 AND s.component_id = 'total') AS latest_date
  FROM d ORDER BY d.dataset
"""

_SERIES_SQL = """
WITH RECURSIVE c AS (
  (SELECT entity_id FROM panels.snapshots WHERE provider = 'cftc' AND dataset = $1 ORDER BY entity_id LIMIT 1)
  UNION ALL
  SELECT n.entity_id FROM c, LATERAL (
    SELECT entity_id FROM panels.snapshots
     WHERE provider = 'cftc' AND dataset = $1 AND entity_id > c.entity_id ORDER BY entity_id LIMIT 1) n)
SELECT $1::text AS dataset, c.entity_id AS contract,
       (SELECT min(as_of_date) FROM panels.snapshots s WHERE s.provider = 'cftc' AND s.dataset = $1
           AND s.entity_id = c.entity_id AND s.component_id = 'total') AS first_date,
       (SELECT max(as_of_date) FROM panels.snapshots s WHERE s.provider = 'cftc' AND s.dataset = $1
           AND s.entity_id = c.entity_id AND s.component_id = 'total') AS latest_date
  FROM c ORDER BY c.entity_id
"""

# The measures are JSON text: the casts to numeric give Decimal, never float.
_VALUES_SQL = """
SELECT as_of_date AS date, component_id AS "group",
       (measures->>'long')::numeric AS long, (measures->>'short')::numeric AS short,
       (measures->>'spread')::numeric AS spread, (measures->>'open_interest')::numeric AS open_interest,
       (measures->>'rept_long')::numeric AS rept_long,
       (measures->>'traders')::int AS traders, (measures->>'traders_long')::int AS traders_long,
       (measures->>'traders_short')::int AS traders_short, (measures->>'traders_spread')::int AS traders_spread,
       (measures->>'rept_traders_long')::int AS rept_traders_long,
       (measures->>'rept_traders_short')::int AS rept_traders_short,
       (measures->>'top4_gross_long')::numeric AS top4_gross_long,
       (measures->>'top4_gross_short')::numeric AS top4_gross_short,
       (measures->>'top4_net_long')::numeric AS top4_net_long,
       (measures->>'top4_net_short')::numeric AS top4_net_short,
       (measures->>'top8_gross_long')::numeric AS top8_gross_long,
       (measures->>'top8_gross_short')::numeric AS top8_gross_short,
       (measures->>'top8_net_long')::numeric AS top8_net_long,
       (measures->>'top8_net_short')::numeric AS top8_net_short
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
    """The positions of one trader group in one contract on one report date, in contracts, with the numbers of traders
    and, for the "total" group, the concentration ratios in percent of the open interest."""

    contract: str
    dataset: str
    date: dt.date
    group: str
    long: Decimal | None
    short: Decimal | None
    spread: Decimal | None
    open_interest: Decimal | None
    rept_long: Decimal | None
    traders: int | None
    traders_long: int | None
    traders_short: int | None
    traders_spread: int | None
    rept_traders_long: int | None
    rept_traders_short: int | None
    top4_gross_long: Decimal | None
    top4_gross_short: Decimal | None
    top4_net_long: Decimal | None
    top4_net_short: Decimal | None
    top8_gross_long: Decimal | None
    top8_gross_short: Decimal | None
    top8_net_long: Decimal | None
    top8_net_short: Decimal | None


async def _stored(dataset: str) -> list[dict]:
    return await _readers._read(_SERIES_SQL, dataset)


async def _reports(contract: str) -> list[dict]:
    return await _readers._read(_CONTRACT_SQL, contract)


def _stale(row: dict) -> bool:
    return (today_et() - row["latest_date"]).days > _STALE_DAYS


def _check_dataset(dataset: str | None, known: list[str]) -> None:
    if dataset is not None and dataset not in known:
        raise ValueError(f"{dataset!r} is not a stored CFTC dataset: use one of {', '.join(known)}")


async def _positions(dataset: str, contract: str, start: dt.date, end: dt.date) -> list[dict]:
    return await _readers._read(_VALUES_SQL, dataset, contract, start, end)


async def cftc_cot_series(dataset: str | None = None) -> list[CftcCotSeries]:
    """Each CFTC contract by dataset and code, with its first and latest report dates and stale flag.
    Source: U.S. CFTC Commitments of Traders, via panels.snapshots.

    dataset (for example "cot_legacy_futures") keeps only the contracts of that dataset. A dataset that the table does
    not have raises ValueError.
    """
    known = [r["dataset"] for r in await _reports("")]  # each dataset has a row, also for no contract
    _check_dataset(dataset, known)
    parts = await asyncio.gather(*(_stored(d) for d in ([dataset] if dataset else known)))
    return [CftcCotSeries(**r, stale=_stale(r)) for part in parts for r in part]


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
    reports = await _reports(contract.strip().upper() if isinstance(contract, str) else "")
    _check_dataset(dataset, [r["dataset"] for r in reports])
    found = [r for r in reports if r["latest_date"] and dataset in (None, r["dataset"])]
    if not found:
        raise ValueError(f"{contract!r} is not a stored CFTC contract code: use a code from cftc_cot_series(), "
                         "such as 001602")
    if len(found) > 1:
        raise ValueError(f"{contract!r} is a contract of {len(found)} datasets: give dataset=, one of "
                         f"{', '.join(r['dataset'] for r in found)}")
    picked = found[0]
    if _stale(picked):
        return _readers._hidden(picked["contract"], picked["latest_date"], "stale")
    rows = await _positions(picked["dataset"], picked["contract"], start, end)
    return [CftcCotPosition(contract=picked["contract"], dataset=picked["dataset"], **r) for r in rows]
