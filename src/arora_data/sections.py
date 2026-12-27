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
  the filing header and the EX-13 (rule S3), or no call when the document is the full submission text. Each file stays
  in the disk cache (_sec.py).
- The text is the text of usa_current_reports() (rule E1: no title, script, style or hidden XBRL block). A .txt document
  (the filings before about 2001) is read as text, with the same heading rules (rule S5).

The functions give the rows as SEC sends them, with these rules:
- One row for each asked section that the report has, in the order of the report. The text is from the line after the
  heading to the next item or part heading (or to the signatures). The page footers of the report stay in the text.
  A heading line with no title takes the next line as its title (for a heading in a table, the title is in the
  next cell). Thus a heading with no title at all gives its first text line as the title.
- S1: the table of contents, the page headers and some sentences repeat a heading ("Item 7 ..."). The function takes
  the headings that are in the order of the form and that have the most text together. A heading that repeats the item
  before it continues that section. Some lines are sentences: "Item 7A of this report" (a small letter with no point or
  dash after the number), "Item 7A, ..." and 'Item 2. "Management's Discussion ...' (a comma or a quotation mark). But
  a line in capital letters is a heading, and also a line that has only the title of a clear heading of this item (for
  example of the table of contents). In a full submission text, only the first document is the report.
- S2: a section that can be wrong gives a UserWarning with S2, the accession and the item, and its row. The cases are:
  the section holds a heading of another item, or a line of another item with a comma or a quotation mark before the
  title; the body has no heading for the next item (its text can be at the end of the section); 2 headings of one item
  have different titles; another heading of the item has much more text (more than 2,000 characters); the section has
  less than 20 characters (but not "None.", "Not applicable." or "Not required."); the section ends at a line that can be a sentence:
  "Part II, Item 1 ..." or "Part II of ..." in small letters, or a line that starts with "Signature" and that has an
  item after it. Such a section can also be right, for example the last item before Part IV in a 10-K/A, or
  an item with a page header that has no title.
  S2 finds only these cases. It does not find, for example:
  - a section of a 10-Q that goes on because the report has no line for the next item at all;
  - a line in the text that looks exactly like a heading of an item or a part ("Item 7A. Market Risk", "Part II",
    "PART II, ITEM 1A. RISK FACTORS"): it can move the start or the end of a section.
  A report with a comma or a quotation mark in all its item headings, also in the table of contents, gives no sections
  and a warning.
- S3: an item that refers to Exhibit 13 gives the text of the EX-13 (the whole annual report). When SEC has no filing
  header (older filings), the EX-13 comes from the full submission text. A filing with no EX-13 raises ValueError with
  S3 and the accession.
- S4: a 10-Q has the items 1 and 2 in Part I and in Part II, thus the function finds "Part I" and "Part II" first.
  A 10-Q with no Part I or Part II heading raises ValueError with S4 and the accession.
- An asked section that the report does not have (for example Item 1C before 2023, or a 10-K/A with Part III only)
  gives no row and a warning with the accession and the item: no data is lost in silence.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import html
import math
import re
import warnings
from functools import partial
from typing import NamedTuple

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
# "Item 1" and "A. Risk Factors" on 2 lines are one heading.
_ITEM = re.compile(r"^item\s+(\d{1,2}(?:[a-c]|\s[a-c](?=\.))?)\b([\s.:—–-]*)(.*)$", re.IGNORECASE | re.MULTILINE)
_PART = re.compile(r"^part\s+(i{1,3}|iv)\b([ \t.:—–-]*)(.*)$", re.IGNORECASE | re.MULTILINE)
# "SIGNATURES Pursuant to ...", "SIGNATURE(S)" and "Signatures of the Registrant" too, but not "Signature Bank".
_SIGNATURE = re.compile(r"^(?:SIGNATURES\b|(?i:signatures?(?:\s+page)?[\W\d]*$)"
                        r"|S(?:IGNATURE|ignatures?)(?:[ \t]*\(|[ \t]+(?i:of|and|pursuant)\b))", re.MULTILINE)
# The items that each part of a 10-Q can have. Another number is a sentence, for example "Item 7A of our Form 10-K".
_ITEMS = {"I": {"1", "2", "3", "4"}, "II": {"1", "1A", "2", "3", "4", "5", "6"}}
# An EX-13 in a full submission text: its file name (not in the oldest filings) and its text.
_EX13_TEXT = re.compile(r"^<TYPE>EX-13[^\n]*\n(?:<FILENAME>([^\n]*)\n|(?!</?TEXT>|<FILENAME>)[^\n]*\n)*?<TEXT>\n(.*?)^</TEXT>$",
                        re.MULTILINE | re.DOTALL | re.IGNORECASE)
_REFERENCE = re.compile(r"incorporated\s+(?:herein\s+)?by\s+reference", re.IGNORECASE)
_EX13 = re.compile(r"exhibit\s+13|annual\s+report\s+to\s+(?:share|stock)holders", re.IGNORECASE)
# Not "this annual report" or "annual report on Form 10-K": that is the report itself, or another 10-K.
_ANNUAL = re.compile(r"exhibit\s+13|(?<!\bthis\s)annual\s+report(?!\s+on\s+(?:this\s+)?form)", re.IGNORECASE)
_MARKS = ("\"", "“", "'", "‘", ",", ";")  # before the title of an item: mostly a sentence
_EMPTY = 20  # characters: a shorter section is probably wrong
_SHORT = 2_000  # characters: a longer item is the text itself, not a reference
# The item that each 10-K has after these sections: a section that goes past it holds the text of that item too.
_NEXT = {"1": "2", "1A": "2", "1C": "2", "7": "8", "7A": "8"}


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


def _name(m: re.Match[str]) -> str:
    return re.sub(r"\s", "", m[1]).upper()


def _is_sentence(m: re.Match[str]) -> bool:
    """Can the line be a sentence, not an item heading: "Item 7A of this report", 'Item 2. "Management's ...'? A line
    in capital letters is a heading, and also "Item 1 and 2. Business and Properties"."""
    if re.match(r"and\s+\d{1,2}[a-c]?\s*[.:—–-]", m[3], re.IGNORECASE):
        return False
    return not m[0].isupper() and (m[3][:1] in _MARKS or (not m[2].strip() and m[3][:1].islower()))


def _title(m: re.Match[str]) -> tuple[str, str]:
    """The item and the letters of its title: "Item 1, Business" and "Item 1. Business 3" have the same one."""
    return _name(m), re.sub(r"[\W\d]", "", m[3].lower())


def _unclear(m: re.Match[str]) -> bool:
    """Can the part line be a sentence: "Part II, Item 7 of this report", "Part II of the report"? It can also be a heading:
    "Part II, Item 1. Legal Proceedings". A line in capital letters is a heading."""
    title = re.sub(r"^\W+", "", m[3])
    known = re.match(r"(?:other|financial)\s+information", title)
    return not m[0].isupper() and not known and (title[:4].lower() == "item" or title[:1].islower())


def _items(text: str, start: int, end: int) -> list[re.Match[str]]:
    """The item headings from start to end, with the table of contents and the page headers. A line that looks like a
    sentence is a heading when it has only the title of a clear heading, for example of the table of contents."""
    lines = list(_ITEM.finditer(text))
    titles = {_title(m) for m in lines if not _is_sentence(m)}
    return [m for m in lines if start <= m.start() < end and (not _is_sentence(m) or _title(m) in titles)]


def _parts(text: str, kind: str) -> dict[str, re.Match[str]]:
    """The heading of each part: its last line that is not a page header. After a page header the items go on."""
    items = [(m.start(), _order(_name(m))) for m in _items(text, 0, len(text))]

    def last(lines: list[re.Match[str]]) -> dict[str, re.Match[str]]:
        parts: dict[str, re.Match[str]] = {}
        before = None
        for m in lines:
            name = m[1].upper()
            if name == before and _unclear(parts[name]) <= _unclear(m):  # a clear line takes the place of an unclear one
                after = next((at for at, _ in items if at > m.start()), len(text))
                run = [order for at, order in items if parts[name].start() < at <= after]
                inline = re.match(r"\W*item", parts[name][3], re.IGNORECASE)  # the item is on the part line
                if len(run) > (0 if inline else 1) and run == sorted(run):  # an item stands between the 2 lines
                    continue
            parts[name], before = m, name
        return parts

    found = [m for m in _PART.finditer(text) if kind == "10-K" or m[1].upper() in ("I", "II")]
    parts = last(found)
    starts = [parts[name].start() for name in sorted(parts)]  # I, II, III, IV
    return parts if starts == sorted(starts) else last([m for m in found if not _unclear(m)])


class _Body(NamedTuple):
    """The headings of a 10-K, or of one part of a 10-Q."""

    chain: list[re.Match[str]]  # the heading of each section
    heads: list[re.Match[str]]  # all of them, with the table of contents and the page headers
    sizes: dict[int, int]  # the characters from each heading (its start) to the next one
    most: dict[str, int]  # the most characters after a heading of each item, with its page headers


def _headings(text: str, start: int, end: int, part: str | None) -> _Body:
    """S1: the headings of the body from start to end."""
    found = _items(text, start, end)
    sizes = {h.start(): stop - h.end() for h, stop in zip(found, [*(n.start() for n in found[1:]), end], strict=False)}
    heads = [m for n, m in enumerate(found) if not n or _name(found[n - 1]) != _name(m)]  # a page header: the same section
    most: dict[str, int] = {}
    best: list[tuple[int, list[re.Match[str]]]] = []  # for each heading: the chain with the most text that it ends
    for m, stop in zip(heads, [*(h.start() for h in heads[1:]), end], strict=False):
        name, size = _name(m), stop - m.end()
        if part and name not in _ITEMS[part]:
            continue
        most[name] = max(most.get(name, 0), size)
        chars, chain = max((b for b in best if _order(_name(b[1][-1])) < _order(name)), key=lambda b: b[0], default=(0, []))
        best.append((chars + size + 1, [*chain, m]))  # + 1: a heading with no text counts too
    chain = max(best, key=lambda b: b[0], default=(0, []))[1]
    return _Body(chain, [h for h in found if _name(h) in most], sizes, most)  # heads: only the items of this part


def _same_title(a: re.Match[str], b: re.Match[str]) -> bool:
    """Is one of the 2 headings a page header of the other? It repeats the title, or a part of it, or has none."""
    x, y = (re.sub(r"\W|continued", "", m[3].lower()) for m in (a, b))
    return x.startswith(y) or y.startswith(x)


def _missing(item: str, later: str | None, most: dict[str, int], follows: str | None) -> set[str]:
    """The items between item and the next heading of the body: named in another place only, or in each such report."""
    last = _order(later) if later else (99, "")
    lost = {i for i in most if _order(item) < _order(i) < last}
    if follows and last > _order(follows):
        lost.add(follows)
    return lost


def _again(c: re.Match[str], heads: list[re.Match[str]]) -> bool:
    """Does the heading come again before another item, with another title? Then one of them is a sentence."""
    after = [h for h in heads if h.start() > c.start()]
    end = next((h.start() for h in after if _name(h) != _name(c)), math.inf)
    return any(h.start() < end and not _same_title(c, h) for h in after)


def _doubt(body: _Body, at: int, own: str, stop: int, follows: str | None) -> str | None:
    """S2: why the section of heading number at, with the text own to stop, can be wrong. follows: see _NEXT."""
    chain, heads, sizes, most = body
    m, later = chain[at], chain[at + 1] if at + 1 < len(chain) else None
    item, ends = _name(m), _name(later) if later else None
    taken = {_name(c) for c in chain} - {ends}
    # A heading in the section: of an item that has no section, or of the item that ends this section.
    if inside := {_name(h) for h in heads if m.start() < h.start() < stop} - taken:
        return f"the section holds a heading of Item {', '.join(sorted(inside, key=_order))}"
    if lost := _missing(item, ends, most, follows):
        return (f"no heading in the body for Item {', '.join(sorted(lost, key=_order))}: its text can be at the end of "
                "this section")
    if again := [_name(c) for c in (m, later) if c and _again(c, heads)]:
        return f"2 headings with different titles for Item {', '.join(again)}"
    first = chain[at - 1].start() if at else m.start()
    before = max((sizes[h.start()] for h in heads if first < h.start() < m.start() and _name(h) == item), default=0)
    if before > _SHORT:
        return f"an earlier heading of this item has {before} characters after it"
    if most[item] > len(own) + _SHORT:
        return f"{len(own)} characters, and another heading of this item has {most[item]}"
    return None


def _cut(own: str, stop: int, parts: dict[str, re.Match[str]], sign: list[int], more: bool) -> str | None:
    """S2: has the section almost no text, or does it end at a line that can be a sentence?"""
    # With no page number.
    if len(own) < _EMPTY and re.sub(r"[\W\d]", "", own.lower()) not in ("none", "notapplicable", "notrequired"):
        return f"only {len(own)} characters"
    if line := next((m for m in parts.values() if m.start() == stop and _unclear(m)), None):
        return f"it ends at the line {line[0][:60]!r}: a part heading, or a sentence"
    if stop in sign and more:
        return "it ends at a line that starts with 'Signature', and an item comes after it"
    return None


def _marked(text: str, m: re.Match[str], stop: int, part: str | None) -> str | None:
    """S2: does the section of heading m hold a line of another item with a comma or a quotation mark?"""
    for line in _ITEM.finditer(text, m.end(), stop):
        item = _name(line)
        if line[3][:1] in _MARKS and item != _name(m) and (not part or item in _ITEMS[part]):
            return f"the section holds the line {line[0][:60]!r}: a sentence, or the heading of Item {item}"
    return None


def _split(text: str, kind: str, where: str) -> list[tuple[str | None, str, str | None, str, str | None]]:
    """(part, item, title, text, doubt) of each section of the form scope that the text has. S1, S2, S4."""
    parts = _parts(text, kind)
    if kind == "10-Q":
        if "I" not in parts or "II" not in parts or parts["I"].start() > parts["II"].start():
            raise ValueError(f"S4 {where}: no Part I and Part II headings in this order")
        regions: dict[str | None, tuple[int, int]] = {
            "I": (parts["I"].start(), parts["II"].start()), "II": (parts["II"].start(), len(text))}
    else:
        regions = {None: (0, len(text))}
    sign = [m.start() for m in _SIGNATURE.finditer(text)]
    found: list[tuple[str | None, str, str | None, str, str | None]] = []
    for part, (start, end) in regions.items():
        body = _headings(text, start, end, part)
        stops = sorted([*(m.start() for m in body.chain), *(p.start() for p in parts.values()), *sign, end])
        for at, m in enumerate(body.chain):
            if (part, item := _name(m)) not in _SCOPE[kind]:  # the caller keeps the asked (part, item)
                continue
            stop = next(s for s in stops if s > m.start())
            own = text[m.end():stop].strip()
            # The last section before the signatures: an amendment with these items only.
            only = kind == "10-Q" or (m is body.chain[-1] and stop in sign)
            more = part == "I" or any(h.start() > stop for h in body.heads)  # after Part I comes Part II
            doubt = _doubt(body, at, own, stop, None if only else _NEXT[item]) or (
                _cut(own, stop, parts, sign, more) or _marked(text, m, stop, part))
            found.append((part, item, m[3].strip() or None, own, doubt))
    return found


def _own_ex13(text: str, acc: str) -> str:
    """S3: the text of the EX-13 documents in a full submission text; empty when there is none."""
    return "\n".join(current._text(body.encode(), name or ".txt", acc) for name, body in _EX13_TEXT.findall(text))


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
    except _sec.SecNotFound:  # an older filing: SEC has only the full submission text
        name = f"{acc}.txt"
        try:
            text = await _sec.get(_sec.archives_url(cik, acc, name), partial(current._text, name=name, where=acc))
        except _sec.SecNotFound:
            raise ValueError(f"S3 {acc}: an item refers to Exhibit 13, and SEC has no filing header and no full "
                             "submission text for it") from None
        if not (own := _own_ex13(text, acc)):
            raise ValueError(f"S3 {acc}: an item refers to Exhibit 13, and the filing has no EX-13") from None
        return own
    texts = [await _sec.get(_sec.archives_url(cik, acc, n), partial(current._text, name=n, where=acc)) for n in names]
    return "\n".join(texts)


async def _filing(ticker: str, row: dict, kind: str, asked: set[tuple[str | None, str]]) -> list[ReportSection]:
    acc, cik = row["accession_number"], row["cik"]
    if (text := await current._main(row)) is None:  # E5: the stored link, else the full submission text
        return []
    # In a full submission text, the report is the first document: an exhibit can have item headings too.
    report = text[:end.start()] if (end := current._END.search(text)) else text
    found = [f for f in _split(report, kind, acc) if (f[0], f[1]) in asked]
    if missing := sorted(asked - {(f[0], f[1]) for f in found}, key=lambda s: (s[0] or "", _order(s[1]))):
        lines = {_name(m) for m in _ITEM.finditer(report)}
        warnings.warn(f"{acc}: the {row['form']} has no heading for " + ", ".join(
            (f"Part {p} Item {i}" if p else f"Item {i}") + (" that the function can use (some lines start with it)"
                                                            if i in lines else "") for p, i in missing), stacklevel=2)
    rows = []
    for part, item, title, own, doubt in found:
        section, refers = own, len(own) < _SHORT and _REFERENCE.search(own)
        if refers and _ANNUAL.search(own) and (exhibit := _own_ex13(text, acc)):
            section = exhibit
        elif refers and _EX13.search(own):
            section = await _ex13(cik, acc)
        elif doubt:
            warnings.warn(f"S2 {acc}: look at {f'Part {part} ' if part else ''}Item {item}: {doubt}", stacklevel=2)
        rows.append(ReportSection(ticker=ticker, accession_number=acc, form=row["form"], filed_date=row["filed_date"],
                                  period_of_report=row["period_of_report"], part=part, item=item, title=title,
                                  text=section, chars=len(section)))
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

    The content comes from SEC: set ARORA_SEC_USER_AGENT first (README). One SEC call for each filing (about 0.2 s).
    An item that refers to Exhibit 13 adds the filing header and each EX-13; or the header and the full submission text,
    when SEC has no header; or no call, when the report is a full submission text. The next call for the same dates
    sends no SEC call (the disk cache). A filing that a rule refuses raises ValueError with the rule id and the
    accession. An asked section that a report does not have gives no row and a warning.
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
