"""The beneficial ownership reports (SEC Schedules 13D and 13G) of a company: who reports 5 % or more of a class of its
shares, with the voting and dispositive power and the percent of the class. Source: FMP (Financial Modeling Prep), via
gov.beneficial_ownership.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-19: about 693,000 rows, all from FMP, one row for each reporting person in each filing (thus a
filing with 2 persons, for example a fund company and its owner, gives 2 rows). A large company can have some hundred
rows, from the 1990s. The table is large: usa_beneficial_ownership() reads it only through its index on (symbol,
filing_date).

usa_beneficial_ownership() gives the rows as the table stores them, with these rules:
- symbol is the ticker for which FMP gave the row. cik and cusip are those of the company that the schedule is about
  (the issuer). FMP also gives, under a ticker, the schedules that the company of the ticker filed about other
  issuers: a bank files schedules about the companies whose shares it holds, thus its ticker can have rows with some
  hundred CIKs.
- By default (own_only=True) usa_beneficial_ownership() gives only the schedules about the company of the ticker: the rows
  whose cik is the CIK of the ticker in reference.company_profiles (operator decision of 2026-12-20). own_only=False
  gives every row under the ticker. With own_only=True, a ticker with no CIK in reference.company_profiles raises
  ValueError.
- A company whose CIK changed has only the reports under its present CIK. With own_only=True, one UserWarning names
  the rows from start to end that are not given when all the rows of the ticker are under other CIKs, or when another
  CIK with 5 or more reporting persons ends by the first report of the present CIK (Coverage O1, 2026-12-22). The rule
  uses all the dates of the ticker, not only start to end. Such a CIK can also be another company that had the ticker
  before, thus the function does not add its rows.
- amount_beneficially_owned is the number of shares, and percent_of_class is a percent (7.5 is 7.5 %). A report of 0
  shares and 0.0 % is an exit: the person no longer holds 5 %.
- type_of_reporting_person is the SEC code, or codes, of the person: for example "IA" (investment adviser), "HC"
  (parent holding company), "IN" (individual), "IC, CO".
- The table has no form type: url gives the filing, and its name often shows 13D or 13G. accepted_date is a date with
  no time. The rows of one filing date, person and CIK come in the order of transaction_hash (the same on each call).
"""
from __future__ import annotations

import datetime as dt
import warnings
from decimal import Decimal

from arora_data._readers import _check_range, _read, _ticker
from arora_data.catalog import _Row
from arora_data.dates import today_et

# The (symbol, filing_date DESC) index serves this read: the table has about 693,000 rows.
_SQL = """
SELECT symbol, cik, cusip, filing_date, accepted_date, name_of_reporting_person, citizenship, type_of_reporting_person,
       sole_voting_power, shared_voting_power, sole_dispositive_power, shared_dispositive_power,
       amount_beneficially_owned, percent_of_class, url
  FROM gov.beneficial_ownership
 WHERE symbol = $1 AND filing_date >= $2 AND filing_date <= $3
 ORDER BY filing_date, name_of_reporting_person, cik, transaction_hash
"""
# The unique index on ticker serves this read.
_CIK_SQL = "SELECT cik FROM reference.company_profiles WHERE ticker = $1"

_OLD_CIK_PERSONS = 5  # from the data: with 3 a company that only files about others warns, with 8 a real old CIK does not
_NAMED_CIKS = 3


class BeneficialOwnership(_Row):
    """One reporting person in one Schedule 13D or 13G."""

    symbol: str
    cik: str | None
    cusip: str | None
    filing_date: dt.date
    accepted_date: dt.date | None
    name_of_reporting_person: str | None
    citizenship: str | None
    type_of_reporting_person: str | None
    sole_voting_power: int | None
    shared_voting_power: int | None
    sole_dispositive_power: int | None
    shared_dispositive_power: int | None
    amount_beneficially_owned: int | None
    percent_of_class: Decimal | None
    url: str | None


def _warn_hidden(ticker: str, cik: str, rows: list[dict], start: dt.date, end: dt.date) -> None:
    """One UserWarning when own_only=True possibly hides reports about the company itself from start to end. rows are
    all the rows of the ticker, oldest first."""
    own = [r["filing_date"] for r in rows if r["cik"] == cik]
    others: dict[str | None, list[dict]] = {}
    for r in rows:
        if r["cik"] != cik:
            others.setdefault(r["cik"], []).append(r)
    if own:  # keep only a CIK that looks like an old one: it ends by the first own report, and many persons report on it
        others = {c: g for c, g in others.items() if g[-1]["filing_date"] <= own[0]
                  and len({(r["name_of_reporting_person"] or "").lower() for r in g}) >= _OLD_CIK_PERSONS}
    hidden = {c: days for c, g in others.items()
              if (days := [r["filing_date"] for r in g if start <= r["filing_date"] <= end])}
    if not hidden:
        return
    ciks = sorted(hidden, key=lambda c: len(hidden[c]), reverse=True)
    names = ", ".join(str(c) for c in ciks[:_NAMED_CIKS])
    if len(ciks) > _NAMED_CIKS:
        names += f" and {len(ciks) - _NAMED_CIKS} more"
    days = [d for g in hidden.values() for d in g]
    # No registry, so it is not deduplicated: warnings.warn shows a warning once per calling line.
    warnings.warn_explicit(
        f"{ticker}: {len(days)} rows under CIK {names} ({min(days)} to {max(days)}) are not given. It can be an old CIK "
        "of the company, or another company. own_only=False gives them", UserWarning, __file__, 0)


async def usa_beneficial_ownership(
    ticker: str, start: dt.date | None = None, end: dt.date | None = None, own_only: bool = True
) -> list[BeneficialOwnership]:
    """The Schedule 13D and 13G reports under one ticker, with a filing date from start (default: the first) to end
    (default: today in US/Eastern), oldest first. Source: FMP.

    ticker is, for example, "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). A ticker with no report
    gives an empty list, not an error. own_only=True (default) keeps the reports about the company of the ticker (its
    CIK in reference.company_profiles; a ticker with no CIK there raises ValueError); own_only=False gives also the
    reports about other issuers that the company filed: see cik in the module notes.
    """
    if not isinstance(ticker, str) or not ticker.strip():
        raise ValueError(f"{ticker!r} is not a ticker")
    start, end = start or dt.date.min, end or today_et()
    _check_range(start, end)
    key = _ticker(ticker) or ""
    if not own_only:
        return [BeneficialOwnership(**r) for r in await _read(_SQL, key, start, end)]
    found = await _read(_CIK_SQL, key)
    cik = found[0]["cik"] if found else None
    if cik is None:
        raise ValueError(f"{key} has no CIK in reference.company_profiles: give own_only=False for all its rows")
    # All the dates: a short range cannot show if a CIK is an old one (at most 3,419 rows, 0.5 s, on 2026-12-22).
    rows = await _read(_SQL, key, dt.date.min, dt.date.max)
    _warn_hidden(key, cik, rows, start, end)
    return [BeneficialOwnership(**r) for r in rows if r["cik"] == cik and start <= r["filing_date"] <= end]
