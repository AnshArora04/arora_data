"""The names, units and commodity of each contract of the CFTC Commitments of Traders (COT) report. Source: U.S.
Commodity Futures Trading Commission (CFTC), Commitments of Traders, via panels.cftc_contracts.

CFTC data is a work of the US Government and is in the public domain. The CFTC web policy asks for an acknowledgement
of the CFTC as the source: "Source: U.S. CFTC Commitments of Traders". arora_data has no affiliation with the CFTC, and
the CFTC does not endorse it.

Use cftc_contracts() to find a contract by its name, then give its dataset and contract code to cftc_cot(). The
datasets and the codes are the same as in cftc_cot_series().

The table has one row for each version of the text of a contract: one combination of the 6 text fields for a dataset
and code, with the first and last report date where the CFTC shows that text. The CFTC changes the text of a code over
time (for example, in "cot_legacy_futures", the market_and_exchange_names of "067651" is "CRUDE OIL, LIGHT SWEET -
NEW YORK MERCANTILE EXCHANGE" from 2000-02-08 to 2022-02-01, then "WTI-PHYSICAL - NEW YORK MERCANTILE EXCHANGE"). Each
weekday the main repo's CFTC job reads the text of the full CFTC
history of the 6 datasets. A new text makes a new row, and a known text only gets a wider date range.

The facts on 2026-12-20 at 11:22 ET (the latest last_date is 2026-12-16):
- 6,342 rows for 3,601 dataset and code pairs (1,015 codes). By dataset, rows and codes: "cot_legacy_futures" 1,720
  and 971 from 1986-01-15, "cot_legacy_combined" 1,741 and 962 from 1995-03-21, "cot_disaggregated_futures" 1,126
  and 666, "cot_disaggregated_combined" 1,155 and 696, "cot_tff_futures" 299 and 152, "cot_tff_combined" 301 and
  154. The last 4 start on 2006-06-13.
- 1,574 pairs have more than 1 version (at most 8). In 60 pairs the dates of 2 versions overlap, because the text
  changes and then changes back (for example the commodity_name of "133742" in "cot_legacy_futures").
- latest is True for the version with the latest last_date of its pair. This is exactly 1 row for each pair: no 2
  versions of a pair have the same last_date. When the pair still has reports, it is the current text. In 50 pairs it
  is not the version with the latest first_date.
- Each contract of cftc_cot_series() (2,635 pairs) has rows here, with the same latest report date. The reverse is not
  true: 966 pairs have no positions in panels.snapshots, thus cftc_cot() raises ValueError for them. They are 518
  "cot_legacy_combined", 364 "cot_disaggregated_combined", 42 "cot_tff_futures" and 42 "cot_tff_combined" pairs.
  The CFTC has no report for them after 2026-06-09, and panels.snapshots holds the combined and TFF reports only from
  2026-11-10. For the same reason, the first_date of a combined or TFF pair can be before its first position.
- contract_units is None in 6 rows (6 "cot_legacy_futures" codes of 1994 and 1995). commodity_group_name and
  commodity_subgroup_name are None in 129 rows. The other text fields have a value in each row. The groups are
  "AGRICULTURE", "FINANCIAL INSTRUMENTS" and "NATURAL RESOURCES".
- The text is as the CFTC sends it, with the spaces at the 2 ends removed. In 57 rows of each TFF dataset,
  contract_units has quote marks (for example "'($50 X S&P 500 INDEX)'"), thus 2 versions can differ only by them.
- contract_units gives the unit of the cftc_cot() values. In 32 rows (12 "cot_legacy_futures" codes, 11
  "cot_legacy_combined" codes and "005603" in the 2 disaggregated datasets), it names thousand bushels, and these
  versions end on or before 2010-04-27. There the cftc_cot() values are in thousand bushels, not in contracts.
"""
from __future__ import annotations

import datetime as dt

from arora_data._db import connection, fetch
from arora_data.catalog import _Row

# The table is small (6,342 rows on 2026-12-20), thus one full read serves each call, and the filters are in Python.
_SQL = """
SELECT dataset, contract_market_code AS contract, market_and_exchange_names, contract_market_name, commodity_name,
       contract_units, commodity_group_name, commodity_subgroup_name, first_date, last_date
  FROM panels.cftc_contracts
 ORDER BY dataset, contract_market_code, first_date
"""
_SEARCHED = ("contract", "market_and_exchange_names", "contract_market_name", "commodity_name")


class CftcContract(_Row):
    """One version of the text of one CFTC contract in one COT dataset, with the first and last report date of it."""

    dataset: str
    contract: str
    market_and_exchange_names: str | None
    contract_market_name: str | None
    commodity_name: str | None
    contract_units: str | None
    commodity_group_name: str | None
    commodity_subgroup_name: str | None
    first_date: dt.date
    last_date: dt.date
    latest: bool


async def _stored() -> list[dict]:
    async with connection() as conn:
        return [dict(r) for r in await fetch(conn, _SQL)]


def _key(text: object) -> str:
    return " ".join(text.split()).lower() if isinstance(text, str) else ""


async def cftc_contracts(dataset: str | None = None, search: str | None = None) -> list[CftcContract]:
    """Each version of the text of each CFTC contract, by dataset, contract code and first_date. latest is True for the
    version with the latest last_date of its dataset and code. Source: U.S. CFTC Commitments of Traders.

    dataset (for example "cot_legacy_futures") keeps only the contracts of that dataset. search (for example "wheat",
    in any case and spacing) keeps only the versions whose contract code, market_and_exchange_names,
    contract_market_name or commodity_name holds it. Each version is searched, thus an old name finds its code too.
    A dataset that the table does not have, or a search with no text, raises ValueError.
    """
    key = None if search is None else _key(search)
    if key == "":
        raise ValueError(f"{search!r} is not a search text: give a part of a name or code, for example 'wheat'")
    rows = await _stored()
    last: dict[tuple[str, str], dt.date] = {}
    for r in rows:
        pair = (r["dataset"], r["contract"])
        last[pair] = max(r["last_date"], last.get(pair, dt.date.min))
    found = [CftcContract(**r, latest=r["last_date"] == last[(r["dataset"], r["contract"])]) for r in rows]
    if dataset is not None:
        known = sorted({c.dataset for c in found})
        if dataset not in known:
            raise ValueError(f"{dataset!r} is not a stored CFTC dataset: use one of {', '.join(known)}")
        found = [c for c in found if c.dataset == dataset]
    if key is not None:
        found = [c for c in found if any(key in _key(getattr(c, f)) for f in _SEARCHED)]
    return found
