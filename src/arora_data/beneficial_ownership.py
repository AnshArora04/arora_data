"""The beneficial ownership reports (SEC Schedules 13D and 13G) of a company: who reports 5 % or more of a class of its
shares, with the voting and dispositive power and the percent of the class. Source: FMP (Financial Modeling Prep), via
gov.beneficial_ownership.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-19: about 693,000 rows, all from FMP, one row for each reporting person in each filing (thus a
filing with 2 persons, for example a fund company and its owner, gives 2 rows). A large company can have some hundred
rows, from the 1990s. The table is large: beneficial_ownership() reads it only through its index on (symbol,
filing_date).

beneficial_ownership() gives the rows as the table stores them, with these rules:
- symbol is the ticker for which FMP gave the row. cik and cusip are those of the company that the schedule is about
  (the issuer). FMP also gives, under a ticker, the schedules that the company of the ticker filed about other
  issuers: a bank files schedules about the companies whose shares it holds, thus its ticker can have rows with some
  hundred CIKs.
- By default (own_only=True) beneficial_ownership() gives only the schedules about the company of the ticker: the rows
  whose cik is the CIK of the ticker in reference.company_profiles (operator decision of 2026-12-20). own_only=False
  gives every row under the ticker. With own_only=True, a ticker with no CIK in reference.company_profiles raises
  ValueError.
- amount_beneficially_owned is the number of shares, and percent_of_class is a percent (7.5 is 7.5 %). A report of 0
  shares and 0.0 % is an exit: the person no longer holds 5 %.
- type_of_reporting_person is the SEC code, or codes, of the person: for example "IA" (investment adviser), "HC"
  (parent holding company), "IN" (individual), "IC, CO".
- The table has no form type: url gives the filing, and its name often shows 13D or 13G. accepted_date is a date with
  no time. The rows of one filing date, person and CIK come in the order of transaction_hash (the same on each call).
"""
from __future__ import annotations

import datetime as dt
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


async def beneficial_ownership(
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
    key = _ticker(ticker)
    if not own_only:
        return [BeneficialOwnership(**r) for r in await _read(_SQL, key, start, end)]
    found = await _read(_CIK_SQL, key)
    cik = found[0]["cik"] if found else None
    if cik is None:
        raise ValueError(f"{key} has no CIK in reference.company_profiles: give own_only=False for all its rows")
    return [BeneficialOwnership(**r) for r in await _read(_SQL, key, start, end) if r["cik"] == cik]
