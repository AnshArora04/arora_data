"""The beneficial ownership reports (SEC Schedules 13D and 13G) of a company: who reports more than 5 % of a class of
its shares, with the voting and dispositive power and the percent of the class. Source: FMP (Financial Modeling Prep),
via gov.beneficial_ownership.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-19: about 693,000 rows, all from FMP, one row for each reporting person in each filing (thus a
filing with 2 persons, for example a fund company and its owner, gives 2 rows). A large company can have some hundred
rows, from the 1990s. The table is large: usa_beneficial_ownership() reads it only through its index on (symbol,
filing_date).

usa_beneficial_ownership() gives the values as the table stores them, with these rules:
- One filing gives only the rows of its newest read. When FMP changes a value or one character of a name, the table
  keeps the old row next to the new one: on 2026-12-26, 138,480 of 695,479 rows (20 %) were from an older read of
  the same filing. A filing is an accession number in url (or the url, if it has no number), a filing
  date and a cik. The function also drops a row that one
  read gives two times (one filing under 2 paths at SEC), and a row whose url is only a folder at SEC when the same
  report is there with its filing.
- A person that only an older read of a filing has is missing. On 2026-12-26, 50 such filings of 246,275 were found (the
  true number can be larger), some with a large number of shares. The old rows do not come back, because most of them
  are wrong. When you need each person of a filing, read the filing in url.
- The newest read is the newest one under the tickers that the call reads. When FMP gives a filing under 2 tickers, the
  table can keep only old rows under one of them: about 1 % of the rows with own_only=False, and less than 0.1 % of the
  rows by default (2026-12-26).
- Do not add the rows of one filing: a parent and its units report the same shares, each in its own row.
- symbol is the ticker for which FMP gave the row. cik and cusip are those of the company that the schedule is about
  (the issuer). FMP also gives, under a ticker, the schedules that the company of the ticker filed about other
  issuers: a bank files schedules about the companies whose shares it holds, thus its ticker can have rows with some
  hundred CIKs.
- By default (own_only=True) usa_beneficial_ownership() gives only the schedules about the company of the ticker: the rows
  whose cik is the CIK of the ticker in reference.company_profiles (operator decision of 2026-12-20). It reads all the
  tickers with this CIK, because the table can have a filing of a company with 2 share classes under only one of its
  tickers. Thus each of these tickers gives the same list, and symbol can be the other ticker.
  The preferred shares and the notes of a company have its CIK too, thus their tickers also give this list.
  cusip shows the share class. own_only=False gives the rows of the one ticker only, about each company: ask for each
  ticker of a company with 2 share classes. With own_only=True, a ticker with no CIK in reference.company_profiles raises
  ValueError.
- The default list does not have a filing that the table has only under the ticker of another company, and there is no
  warning: 1,093 of 226,043 filings on 2026-12-26 (0.5 %), of 465 companies.
- A company whose CIK changed has only the reports under its present CIK. With own_only=True, one UserWarning names
  the rows from start to end that are not given when all the rows of the company's tickers are under other CIKs, or when
  another CIK with 5 or more reporting persons ends by the first report of the present CIK, for all the tickers together or for
  one of them (Coverage O1, 2026-12-22). The rule
  uses all the dates and all the tickers of the company, and the warning names the tickers that have the rows. Such a CIK can also be another company that had the ticker
  before, thus the function does not add its rows.
- amount_beneficially_owned is the number of shares, and percent_of_class is a percent (7.5 is 7.5 %). A report of 0
  shares and 0.0 % says that this person holds no shares now. It is not always a sale: the shares can move to another
  company of the same group, which then files its own report. Look for a report of that group after it.
- type_of_reporting_person is the SEC code, or codes, of the person: for example "IA" (investment adviser), "HC"
  (parent holding company), "IN" (individual), "IC, CO".
- The table has no form type: url gives the filing, and its name often shows 13D or 13G. accepted_date is a date with
  no time. The rows of one filing date, person and CIK come in the order of transaction_hash (the same on each call).
"""
from __future__ import annotations

import datetime as dt
import re
import warnings
from decimal import Decimal

from arora_data._readers import _check_range, _read, _ticker
from arora_data.catalog import _Row
from arora_data.dates import today_et

# The (symbol, filing_date DESC) index serves this read: the table has about 693,000 rows.
_SQL = """
SELECT symbol, cik, cusip, filing_date, accepted_date, name_of_reporting_person, citizenship, type_of_reporting_person,
       sole_voting_power, shared_voting_power, sole_dispositive_power, shared_dispositive_power,
       amount_beneficially_owned, percent_of_class, url, ingested_at
  FROM gov.beneficial_ownership
 WHERE symbol = ANY($1) AND filing_date >= $2 AND filing_date <= $3
 ORDER BY filing_date, name_of_reporting_person, cik, transaction_hash
"""
# Each ticker of the company: the share classes of one company have one CIK. No row for a ticker with no CIK. The table
# is small: it has no index on cik.
_CIK_SQL = """
SELECT ticker, cik FROM reference.company_profiles
 WHERE cik = (SELECT cik FROM reference.company_profiles WHERE ticker = $1) AND cik <> ''
"""

_ACCESSION = re.compile(r"/data/\d+/(\d{18})/")  # the SEC number of the filing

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


def _newest_read(rows: list[dict]) -> list[dict]:
    """The rows of the newest read of each filing, each report one time, in the same order and without ingested_at."""
    # The loader writes one ingested_at for all the rows of one read, also for the rows that did not change.
    keyed = [(m[1] if (m := _ACCESSION.search(r["url"] or "")) else None, r) for r in rows]

    def filing(number: str | None, r: dict) -> tuple:
        return number or r["url"], r["filing_date"], r["cik"]

    newest: dict[tuple, dt.datetime] = {}
    for number, r in keyed:
        key = filing(number, r)
        if key not in newest or r["ingested_at"] > newest[key]:
            newest[key] = r["ingested_at"]
    keyed = [(number, r) for number, r in keyed if r["ingested_at"] == newest[filing(number, r)]]

    def report(r: dict) -> tuple:
        return r["filing_date"], r["cik"], r["name_of_reporting_person"], r["amount_beneficially_owned"]

    numbered = {report(r) for number, r in keyed if number}
    seen, kept = set(), []
    for number, r in keyed:
        values = {k: v for k, v in r.items() if k != "ingested_at"}
        copy = (number or r["url"], *(v for k, v in values.items() if k not in ("symbol", "url")))
        if copy in seen or (number is None and report(r) in numbered):
            continue
        seen.add(copy)
        kept.append(values)
    return kept


def _is_old_cik(group: list[dict], own: list[dict]) -> bool:
    """Do the rows of another CIK look like an old CIK of the company? They end by the first own report, and many persons
    report on it, for all the tickers together or for one of them: the tickers can change to the new CIK on other days."""
    def ends_before(g: list[dict], mine: list[dict]) -> bool:
        return (g[-1]["filing_date"] <= mine[0]["filing_date"]
                and len({(r["name_of_reporting_person"] or "").lower() for r in g}) >= _OLD_CIK_PERSONS)

    return ends_before(group, own) or any(
        ends_before([r for r in group if r["symbol"] == t], mine) for t in {r["symbol"] for r in group}
        if (mine := [r for r in own if r["symbol"] == t]))


def _warn_hidden(ticker: str, cik: str, rows: list[dict], start: dt.date, end: dt.date) -> None:
    """One UserWarning when own_only=True possibly hides reports about the company itself from start to end. rows are
    all the rows of the company's tickers, oldest first."""
    own = [r for r in rows if r["cik"] == cik]
    others: dict[str | None, list[dict]] = {}
    for r in rows:
        if r["cik"] != cik:
            others.setdefault(r["cik"], []).append(r)
    if own:
        others = {c: g for c, g in others.items() if _is_old_cik(g, own)}
    hidden = {c: days for c, g in others.items()
              if (days := [r["filing_date"] for r in g if start <= r["filing_date"] <= end])}
    if not hidden:
        return
    ciks = sorted(hidden, key=lambda c: len(hidden[c]), reverse=True)
    names = ", ".join(str(c) for c in ciks[:_NAMED_CIKS])
    if len(ciks) > _NAMED_CIKS:
        names += f" and {len(ciks) - _NAMED_CIKS} more"
    days = [d for g in hidden.values() for d in g]
    symbols = sorted({r["symbol"] for c in hidden for r in others[c] if start <= r["filing_date"] <= end})
    # No registry, so it is not deduplicated: warnings.warn shows a warning once per calling line.
    warnings.warn_explicit(
        f"{ticker}: {len(days)} rows under CIK {names} ({min(days)} to {max(days)}) are not given. It can be an old CIK "
        f"of the company, or another company. own_only=False for {', '.join(symbols)} gives them", UserWarning, __file__, 0)


async def usa_beneficial_ownership(
    ticker: str, start: dt.date | None = None, end: dt.date | None = None, own_only: bool = True
) -> list[BeneficialOwnership]:
    """The Schedule 13D and 13G reports under one ticker, with a filing date from start (default: the first) to end
    (default: today in US/Eastern), oldest first. Each filing gives the rows of its newest read under the tickers that
    the call reads: a person that only an older read has is missing (see the module notes). Source: FMP.

    ticker is, for example, "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). A ticker with no report
    gives an empty list, not an error. own_only=True (default) keeps the reports about the company of the ticker (its
    CIK in reference.company_profiles; a ticker with no CIK there raises ValueError), from all the tickers of this
    company: GOOG and GOOGL give the same list, and symbol is the ticker that has the stored row. own_only=False gives
    the rows of this one ticker, also those about other issuers that the company filed: see cik in the module notes.
    """
    if not isinstance(ticker, str) or not ticker.strip():
        raise ValueError(f"{ticker!r} is not a ticker")
    start, end = start or dt.date.min, end or today_et()
    _check_range(start, end)
    key = _ticker(ticker) or ""
    if not own_only:
        return [BeneficialOwnership(**r) for r in _newest_read(await _read(_SQL, [key], start, end))]
    found = await _read(_CIK_SQL, key)
    if not found:
        raise ValueError(f"{key} has no CIK in reference.company_profiles: give own_only=False for all its rows")
    # All the dates: a short range cannot show if a CIK is an old one (at most 3,419 rows, 0.5 s, on 2026-12-22).
    cik = found[0]["cik"]
    rows = _newest_read(await _read(_SQL, [r["ticker"] for r in found], dt.date.min, dt.date.max))
    _warn_hidden(key, cik, rows, start, end)
    return [BeneficialOwnership(**r) for r in rows if r["cik"] == cik and start <= r["filing_date"] <= end]
