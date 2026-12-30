"""The pay of the named executives of each company, by year, from the summary compensation table of the company's proxy
statement (DEF 14A), as FMP (Financial Modeling Prep) gives it. Source: FMP, via reference.executive_compensation.

FMP data is for internal use only: do not publish the rows.

The table on 2026-12-28: 370,997 rows for 2,959 tickers, all from FMP. A ticker can have more than 25 years.
The table is large: usa_executive_compensation() reads only the rows of one ticker, through the index on
(ticker, year, name_and_position).

usa_executive_compensation() gives the rows of the table, with these rules:
- One row is one person in one year. name_and_position is the name and the position in one text.
- A company gives the pay of a year in up to 3 proxy statements, and the table keeps the rows of each one with another
  text. The function gives a person and year only from the newest filing (filing_date, then acceptance_time). When this
  filing has the person two times with equal amounts, it gives one row. Rows of one filing with different amounts all
  stay, because no rule shows which one is right. Thus a sum of the pay of a company can still count a person 2 times.
  The newest filing is not always right: in some rows FMP gives it a wrong total or the amounts of another year.
- Same person: the first name, the last name and a suffix (Jr., III) are equal, and no middle name is against it. "Mr."
  and "Dr.", nicknames in brackets or quotes, accents and letter case do not count. When this is not clear, all the
  rows stay, for example for a first name and its short form, a first letter and the full first name, or a name with
  and without Jr. In most cases they also stay for a text that starts with a position, or with the last name first
  ("Van Doe, Ann").
  Two persons can still look like one: when a middle word is missing in one text ("Ann Doe Roe" and "Ann Roe"), when a
  text starts with "Sr." and a position ("Sr. Vice President, Sales" and "Sr. Vice President, Research"), when the last
  name is first and the first name has 2 letters or only capital letters ("Van Doe, Al" and "Van Doe, Ed"), or when
  "Sr." is before a word such as "Chief" or "Executive": it means "Senior" there, thus father and son can be one person.
- All tickers on 2026-12-29: the function gives 254,551 of the 370,997 rows. 5,479 persons and years still have 2 or
  more rows with different amounts from one filing. 14,396 of the rows that it leaves out have another total than the
  newest filing.
- as_of is the date (US/Eastern) of the last write of each row: the newest run has the newest as_of.
- year is the fiscal year of the pay, not the year of the filing (the pay of a fiscal year is in a proxy statement
  of the next year).
- acceptance_time is the time that SEC accepted the filing, as FMP gives it with no time zone (SEC uses US/Eastern).
- total can differ from the sum of the 6 parts by more than 5 (3,995 of the 201,369 rows of 2015 to 2026).
- A few amounts are clearly wrong at FMP: 4 rows have a total above 200 billion, 31 rows have a negative total, and 5
  rows have a year after the year of the filing. Look at the parts before you use a total.
- On 2026-12-29, the newest total of 141 persons and years is below 1/10 of the total in an older filing: the newest or
  the older one can be wrong. For 120 it is more than 10 times an older total: where the parts show the error, it is
  mostly in the older total, which the function leaves out.
- In filings before 2007, option_award can be a number of options or 0: the pay table of that time gave the number of
  options, not their value.
- No quote: the table stores no currency. The SEC rule for this table asks for dollars (17 CFR 229.402, Instruction 2 to
  Item 402(c)), but it does not prove the currency of each FMP row.
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata
from decimal import Decimal

from arora_data._readers import _read, _ticker
from arora_data.catalog import _Row

# fetch() sets the time zone to US/Eastern, thus ingested_at::date is the Eastern date. Both reads lead with ticker, the
# first column of the unique index (ticker, year, name_and_position).
_TICKER_SQL = """
SELECT ticker, cik, company_name, year, name_and_position, salary, bonus, stock_award, option_award,
       incentive_plan_compensation, all_other_compensation, total, filing_date, acceptance_time, filing_url,
       ingested_at::date AS as_of
  FROM reference.executive_compensation
 WHERE ticker = $1
 ORDER BY year DESC, name_and_position
"""

_YEAR_SQL = """
SELECT ticker, cik, company_name, year, name_and_position, salary, bonus, stock_award, option_award,
       incentive_plan_compensation, all_other_compensation, total, filing_date, acceptance_time, filing_url,
       ingested_at::date AS as_of
  FROM reference.executive_compensation
 WHERE ticker = $1 AND year = $2
 ORDER BY name_and_position
"""


_HONORIFICS = frozenset({"mr", "mrs", "ms", "miss", "dr", "prof", "sir"})
_SUFFIXES = frozenset({"jr", "sr", "ii", "iii", "iv"})
_SHORTEST, _LONGEST = 2, 5  # words in a name
# The first word of a position. After a first name and a last name, one of these words ends the name.
_POSITION = re.compile(
    "acting|administrative|and|associate|assistant|board|business|cao|ceo|cfo|chair|chairman|chairperson|"
    "chairwoman|chief|cio|clo|cmo|co|cofounder|company|controller|coo|corporate|cpo|cro|cso|cto|"
    "deputy|director|division|divisional|evp|ex|exec|executive|finance|financial|first|former|formerly|"
    "founder|gc|general|global|gm|group|interim|legal|managing|marketing|member|non|officer|operating|"
    "our|partner|pres|president|previously|principal|regional|retired|secretary|segment|senior|sevp|svp|"
    "technical|treasurer|vice|vp|zone")
_DEGREE = re.compile(r"(?<=\w\w)[,\s]+(?:ph\.?\s?d|m\.d|j\.d|esq|cpa|cfa|mba)\b\.?", re.IGNORECASE)
# A nickname in quotes, or in brackets after the first name or after a letter: Ann (Annie) Doe, Ann B. "Annie" Doe.
_NICKNAME = re.compile(r'\s*["\u201c]\w+["\u201d]|(?:(?<=^)\w+|\b\w\.?)(\s*\([^()]*\))(?=\s*\w)')
_SUFFIX_COMMA = re.compile(r",\s*(?=(?:jr|sr|ii|iii|iv)\b)", re.IGNORECASE)
# "Van Doe, Ann B. President": the last name comes first, thus the first name is after the comma. It is one word with
# one capital letter, then letters, then a position or the end. An honor or a degree ("CBE", "MBChB") is no such word.
_LAST_NAME_FIRST = re.compile(r"([^\W\d_]+\.?(?:[ -]+[^\W\d_]+\.?)+)\s*,\s*([A-Z][^\W\d_A-Z]{2,})"
                              r"(?:\s+[A-Z]\b\.?)*(?:\s+(\w+)|\W|$)")
_NO_FIRST_NAME = frozenset({"current", "esq", "head", "pharm", "previous", "prior"})
_NOT_SENIOR = frozenset({"chair", "chairman", "chairwoman", "chairperson", "ceo", "cfo", "coo", "founder", "former",
                         "president", "retired"})  # after "Sr.", one of these words shows that "Sr." is a suffix
_END_OF_NAME = re.compile(r"[,;:(/|\u2013\u2014]|\s-|-\s|--")


def _last_name_first(text: str) -> bool:
    """Has the text the shape "Van Doe, Ann B. President"? "Ann Doe President, Technology" and "Ann Doe, Advisor to the
    CEO" do not have it: a position is before the comma, or a word that is no position comes after the first name."""
    found = _LAST_NAME_FIRST.match(text)
    if not found:
        return False
    last, first, after = (g.casefold() if g else "" for g in found.groups())
    return (not any(_POSITION.fullmatch(word) or word in _NO_FIRST_NAME for word in [*re.findall(r"\w+", last), first])
            and (not after or bool(_POSITION.fullmatch(after))))


def _person(text: str) -> tuple[tuple[str, ...], str] | None:
    """The name in name_and_position as (its words, its suffix), or None when the text does not show it clearly."""
    plain = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    plain = _DEGREE.sub("", re.sub("['\u2018\u2019`]", "", plain))
    if _last_name_first(plain):
        return None
    plain = _SUFFIX_COMMA.sub(" ", plain.casefold())
    plain = _NICKNAME.sub(lambda m: m[0].replace(m[1], " ") if m[1] else " ", plain)
    words = re.findall(r"[^\W\d_]+", _END_OF_NAME.split(plain, maxsplit=1)[0])
    while words and words[0] in _HONORIFICS:
        words = words[1:]
    name: list[str] = []
    suffix = ""
    for i, word in enumerate(words):
        after = words[i + 1] if i + 1 < len(words) else ""
        if len(name) >= _SHORTEST and (_POSITION.fullmatch(word) or (word == "head" and after == "of")
                                       or (word == "sr" and after and after not in _NOT_SENIOR)):
            break
        if len(name) >= _SHORTEST and word in _SUFFIXES:
            suffix = word
            break
        name.append(word)
    if not name or _POSITION.fullmatch(name[0]):  # a position, with no name or before the name
        return None
    return (tuple(name), suffix) if _SHORTEST <= len(name) <= _LONGEST and len(name[-1]) > 1 else None


def _same_person(a: tuple[tuple[str, ...], str], b: tuple[tuple[str, ...], str]) -> bool:
    """The first name, the last name and the suffix are equal, and no middle name is against it: a middle name can be
    missing or be its first letter."""
    (one, suffix), (two, other) = a, b
    if (one[0], one[-1], suffix) != (two[0], two[-1], other):
        return False
    short, long = sorted((one[1:-1], two[1:-1]), key=len)
    rest = iter(long)
    return all(any(s == x or (1 in (len(s), len(x)) and s[0] == x[0]) for x in rest) for s in short)


def _persons(texts: list[str]) -> list[list[int]]:
    """The places of the texts of each person. Texts with the same letters and digits are one person. When a text fits
    two persons who are not the same ("John Smith" beside "John A. Smith" and "John B. Smith"), only equal names go
    together. A text with no clear name stays alone."""
    names = [_person(t) for t in texts]
    letters = [re.sub(r"[\W_]", "", t).casefold() for t in texts]

    def same(i: int, j: int) -> bool:
        a, b = names[i], names[j]
        return letters[i] == letters[j] or (a is not None and b is not None and _same_person(a, b))

    groups: list[list[int]] = []
    for i in range(len(texts)):
        near = [g for g in groups if any(same(i, j) for j in g)]
        groups = [g for g in groups if g not in near] + [sorted([i, *(j for g in near for j in g)])]
    persons: list[list[int]] = []
    for group in groups:
        if all(same(i, j) for i in group for j in group):
            persons.append(group)
        else:
            keys = [names[i] or letters[i] for i in group]
            persons += [[i for i, k in zip(group, keys, strict=True) if k == key] for key in dict.fromkeys(keys)]
    return persons


_AMOUNTS = ("salary", "bonus", "stock_award", "option_award", "incentive_plan_compensation", "all_other_compensation",
            "total")


def _newest_filing(rows: list[dict]) -> list[dict]:
    """The rows of one year, in the same order: for each person only the rows of the newest filing, and one row when
    that filing has the person two times with equal amounts."""
    keep: set[int] = set()
    for group in _persons([r["name_and_position"] for r in rows]):
        filed = {i: (rows[i]["filing_date"] or dt.date.min, str(rows[i]["acceptance_time"] or "")) for i in group}
        newest = [i for i in group if filed[i] == max(filed.values())]
        keep |= set({tuple(rows[i][a] for a in _AMOUNTS): i for i in reversed(newest)}.values())
    return [r for i, r in enumerate(rows) if i in keep]


class ExecutiveCompensation(_Row):
    """The pay of one executive in one year, from the newest proxy statement that has it."""

    ticker: str
    cik: str | None
    company_name: str | None
    year: int
    name_and_position: str
    salary: Decimal | None
    bonus: Decimal | None
    stock_award: Decimal | None
    option_award: Decimal | None
    incentive_plan_compensation: Decimal | None
    all_other_compensation: Decimal | None
    total: Decimal | None
    filing_date: dt.date | None
    acceptance_time: dt.datetime | None
    filing_url: str | None
    as_of: dt.date


async def usa_executive_compensation(ticker: str, year: int | None = None) -> list[ExecutiveCompensation]:
    """The pay of the named executives of one company, the newest year first. Source: FMP.

    ticker, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B"). year keeps only that fiscal
    year. Each person and year comes from the newest filing (the module text gives the rule and its limits). A ticker or
    a year with no rows gives an empty list. A blank ticker raises ValueError.
    """
    key = _ticker(ticker) or ""
    if not key:
        raise ValueError("give a ticker, for example 'AAPL'")
    rows = await _read(_TICKER_SQL, key) if year is None else await _read(_YEAR_SQL, key, year)
    years: dict[int, list[dict]] = {}
    for r in rows:
        years.setdefault(r["year"], []).append(r)
    return [ExecutiveCompensation(**r) for of_year in years.values() for r in _newest_filing(of_year)]
