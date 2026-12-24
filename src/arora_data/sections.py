"""The narrative sections of each company's annual and quarterly reports: the text of the 10-K Items 1, 1A, 1C, 7 and
7A, and of the 10-Q Part I Item 2 and Part II Item 1A. Source: SEC EDGAR, at call time (the main repo stores only the
list of the filings).

The information on the SEC web site is public information: a user can copy and distribute it without the permission of
the SEC. arora_data has no affiliation with the SEC, and the SEC does not endorse it.

How a call works (reports/functions_onDemand_2026-12-18/PLAN.md, sections 1.4 and 3; scope: answer Q8):
- The filing list comes from filings.filings (as usa_filings() gives it), for the form that the call asks.
- For each filing: one call for the main document (its link is in filings.filings, checked as in usa_current_reports(),
  rule E5; the full submission text when SEC does not serve the stored link now, and no row and a warning when SEC
  has neither). An item that says that it is incorporated by reference from the annual report (Exhibit 13) adds 2 calls:
  the filing header and the EX-13 (rule S3). Each file stays in the disk cache (_sec.py).
- The text is the text of usa_current_reports() (rule E1: no title, script, style or hidden XBRL block). A .txt document
  (the filings before about 2001) is read as text, with the same heading rules (rule S5).

The functions give the rows as SEC sends them, with these rules:
- One row for each asked section that the report has, in the order of the report. The text is from the line after the
  heading to the next item or part heading (or to the signatures). The page footers of the report stay in the text.
  A heading line with no title takes the next line as its title (for a heading in a table, the title is in the
  next cell). Thus a heading with no title at all gives its first text line as the title.
- S1: the table of contents repeats each heading. The function takes the last heading of each item (the body).
- S2: the found items must be in the order of the form. If not, the call raises ValueError with S2 and the accession.
- S3: an item that refers to Exhibit 13 gives the text of the EX-13 (the whole annual report). A filing with no EX-13
  raises ValueError with S3 and the accession.
- S4: a 10-Q has the items 1 and 2 in Part I and in Part II, thus the function finds "Part I" and "Part II" first.
  A 10-Q with no Part I or Part II heading raises ValueError with S4 and the accession.
- An asked section that the report does not have (for example Item 1C before 2023, or a 10-K/A with Part III only)
  gives no row and a warning with the accession and the item: no data is lost in silence.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import html
import re
import warnings
from functools import partial

from arora_data import _readers, _sec, current, usa_filings, usa_industry
from arora_data.catalog import _Row
from arora_data.dates import today_et

# Q8: the sections of each form, (part, item) in the order of the form.
_SCOPE: dict[str, list[tuple[str | None, str]]] = {
    "10-K": [(None, "1"), (None, "1A"), (None, "1C"), (None, "7"), (None, "7A")],
    "10-Q": [("I", "2"), ("II", "1A")]}
_FORMS = {"10-K": "10-K", "10-K/A": "10-K", "10-Q": "10-Q", "10-Q/A": "10-Q"}
# The stored forms of each asked form: a 10-K405 (until 2003) is a 10-K with the Item 405 box. 10-KT is not read.
_READ = {"10-K": ["10-K", "10-K405"]}
_ITEM = re.compile(r"^item\s+(\d{1,2}[a-c]?)\b[\s.:—–-]*(.*)$", re.IGNORECASE | re.MULTILINE)
_PART = re.compile(r"^part\s+(i{1,3}|iv)\b", re.IGNORECASE | re.MULTILINE)
_SIGNATURE = re.compile(r"^signatures?\b", re.IGNORECASE | re.MULTILINE)
_REFERENCE = re.compile(r"incorporated\s+(?:herein\s+)?by\s+reference", re.IGNORECASE)
_EX13 = re.compile(r"exhibit\s+13|annual\s+report\s+to\s+(?:share|stock)holders", re.IGNORECASE)
_SHORT = 2_000  # characters: a longer item is the text itself, not a reference


class ReportSection(_Row):
    """One section of an SEC Form 10-K or 10-Q."""

    ticker: str
    accession_number: str
    form: str
    filed_date: dt.date
    period_of_report: dt.date | None
    part: str | None
    item: str
    title: str | None
    text: str
    chars: int


def _order(item: str) -> tuple[int, str]:
    return int(re.match(r"\d+", item)[0]), item[len(re.match(r"\d+", item)[0]):]  # type: ignore[index]


def _headings(text: str, start: int, end: int) -> dict[str, re.Match[str]]:
    """S1: the last heading of each item from start to end (the table of contents comes first)."""
    return {m[1].upper(): m for m in _ITEM.finditer(text, start, end)}


def _split(text: str, kind: str, where: str) -> list[tuple[str | None, str, str | None, str]]:
    """(part, item, title, text) of each section of the form scope that the text has. S1, S2, S4."""
    parts = {m[1].upper(): m.start() for m in _PART.finditer(text)}  # S1: the last heading of each part
    if kind == "10-Q":
        if "I" not in parts or "II" not in parts or parts["I"] > parts["II"]:
            raise ValueError(f"S4 {where}: no Part I and Part II headings in this order")
        regions: dict[str | None, tuple[int, int]] = {"I": (parts["I"], parts["II"]), "II": (parts["II"], len(text))}
    else:
        regions = {None: (0, len(text))}
    sign = [m.start() for m in _SIGNATURE.finditer(text)]
    found: list[tuple[str | None, str, str | None, str]] = []
    for part, (start, end) in regions.items():
        heads = _headings(text, start, end)
        places = [heads[i].start() for i in sorted(heads, key=_order)]
        if places != sorted(places):  # S2
            raise ValueError(f"S2 {where}: the item headings{f' of Part {part}' if part else ''} are not in the "
                             f"order of the form: {sorted(heads, key=lambda i: heads[i].start())}")
        stops = sorted([*places, *parts.values(), *sign, end])
        for _, item in _SCOPE[kind]:  # the caller keeps the asked (part, item)
            if item in heads:
                m = heads[item]
                stop = next(s for s in stops if s > m.start())
                found.append((part, item, m[2].strip() or None, text[m.end():stop].strip()))
    return found


async def _ex13(cik: str, acc: str) -> str:
    """S3: the text of the EX-13 documents of the filing (2 calls: the filing header, the exhibit)."""
    def listed(body: bytes) -> list[str]:
        entries = current._ENTRY.findall(html.unescape(body.decode("latin-1")))
        names = [n for k, n, _ in entries if k.startswith("EX-13")]
        if not names:
            raise ValueError(f"S3 {acc}: an item refers to Exhibit 13, and the filing has no EX-13")
        return names

    try:
        names = await _sec.get(_sec.archives_url(cik, acc, f"{acc}-index-headers.html"), listed)
    except _sec.SecNotFound:
        raise ValueError(f"S3 {acc}: an item refers to Exhibit 13, and SEC has no filing header for it") from None
    texts = [await _sec.get(_sec.archives_url(cik, acc, n), partial(current._text, name=n, where=acc)) for n in names]
    return "\n".join(texts)


async def _filing(ticker: str, row: dict, kind: str, asked: set[tuple[str | None, str]]) -> list[ReportSection]:
    acc, cik = row["accession_number"], row["cik"]
    if (text := await current._main(row)) is None:  # E5: the stored link, else the full submission text
        return []
    found = [f for f in _split(text, kind, acc) if (f[0], f[1]) in asked]
    if missing := sorted(asked - {(f[0], f[1]) for f in found}, key=lambda s: (s[0] or "", _order(s[1]))):
        warnings.warn(f"{acc}: the {row['form']} has no heading for "
                      f"{', '.join(f'Part {p} Item {i}' if p else f'Item {i}' for p, i in missing)}", stacklevel=2)
    rows = []
    for part, item, title, own in found:
        text = own
        if len(own) < _SHORT and _REFERENCE.search(own) and _EX13.search(own):
            text = await _ex13(cik, acc)
        rows.append(ReportSection(ticker=ticker, accession_number=acc, form=row["form"], filed_date=row["filed_date"],
                                  period_of_report=row["period_of_report"], part=part, item=item, title=title,
                                  text=text, chars=len(text)))
    return rows


async def usa_report_sections(ticker: str, start: dt.date, end: dt.date | None = None, form: str = "10-K",
                          sections: list[str] | None = None) -> list[ReportSection]:
    """The narrative sections of the SEC Forms 10-K or 10-Q of one company, filed from start to end (default: today in
    US/Eastern), oldest filing first. Source: SEC EDGAR, at call time.

    ticker is a ticker of a company at SEC, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B").
    form is "10-K" (the default), "10-K/A", "10-Q" or "10-Q/A" (any case); "10-K" does not give "10-K/A". "10-K" also
    gives the 10-K405 filings (the 10-K with the Item 405 box, until 2003; the row form is "10-K405"). A transition
    report (10-KT) is not read.
    sections keeps these items: for a 10-K "1" (business), "1A" (risk factors), "1C" (cybersecurity), "7" (MD&A) and
    "7A" (market risk); for a 10-Q "2" (Part I, MD&A) and "1A" (Part II, risk factors). The default is all of them.
    An unknown ticker, form or section raises ValueError.

    The content comes from SEC: set ARORA_SEC_USER_AGENT first (README). One SEC call for each filing (about 0.2 s),
    and 2 more for a filing whose item refers to Exhibit 13; the next call for the same dates sends no SEC call (the
    disk cache). A filing that a rule refuses raises ValueError with the rule id and the accession. An asked section
    that a report does not have gives no row and a warning.
    """
    end = end or today_et()
    _readers._check_range(start, end)
    picked = form.strip().upper() if isinstance(form, str) else None
    if picked not in _FORMS:
        raise ValueError(f"form {form!r}: use one of {', '.join(_FORMS)}")
    kind = _FORMS[picked]
    scope = {item: (part, item) for part, item in _SCOPE[kind]}
    if sections is None:
        asked = set(scope.values())
    else:
        good = all(isinstance(s, str) and s.strip().upper() in scope for s in sections)
        if isinstance(sections, str) or not sections or not good:
            raise ValueError(f"sections {sections!r}: for a {kind} use a list of {', '.join(scope)}")
        asked = {scope[s.strip().upper()] for s in sections}
    company = await usa_industry.usa_industry(ticker)
    rows = current._documents(await usa_filings._filings(company.ticker, start, end, _READ.get(picked, [picked])))
    for row in rows:  # E5 for each filing before any SEC call
        current._document(row)

    # 4 = the open calls of _sec: no filing waits in a thread, thus after a refusal no more call starts (Q5).
    gate = asyncio.Semaphore(4)
    refused: list[str] = []  # the accession of the first refusal

    async def one(row: dict) -> list[ReportSection]:
        async with gate:
            if refused:
                return []
            try:
                return await _filing(company.ticker, row, kind, asked)
            except Exception:
                refused.append(row["accession_number"])
                raise

    done = await asyncio.gather(*(one(r) for r in rows))
    return [section for found in done for section in found]
