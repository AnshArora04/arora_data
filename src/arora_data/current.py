"""The current reports of each company: the text of each item of its SEC Forms 8-K and 8-K/A, and of each EX-99
exhibit (the press release). Source: SEC EDGAR, at call time (the main repo stores only the item codes).

The information on the SEC web site is public information: a user can copy and distribute it without the permission of
the SEC. arora_data has no affiliation with the SEC, and the SEC does not endorse it.

How a call works (reports/functions_onDemand_2026-12-18/PLAN.md, sections 1.3 and 3):
- The filing list comes from filings.filings (as usa_filings() gives it), with its item codes. Thus the items filter
  sends no SEC call.
- For each filing: one call for the main document (its link is in filings.filings; for a row that links to the
  filing folder, up to 2000, the full submission text {accession}.txt). When SEC does not serve the stored link now
  (an old document name, for example NVDA 2000 .../0001.txt), one more call reads the full submission text; when SEC
  has neither, the filing gives no row and a warning with the accession. With exhibits=True, also one
  call for the filing header (the index-headers page, for the type of each document) and one for each EX-99 exhibit.
  Each file stays in the disk cache (_sec.py): an SEC filing never changes, thus a second call sends no SEC call.

The functions give the rows as SEC sends them, with these rules:
- One row for each item of the main document (part "item", code "2.02", the heading as title), then one row for
  each EX-99 exhibit (part "exhibit", code "EX-99.1", the SEC description as title), in the order of the filing.
  The cover page before the first item and the signature block after the last item are in no row. In a full submission
  text, only the main document gives items: the next documents of the filing (attached exhibits) are in no row.
- text is the text of the HTML (rule E1): no title, script, style, hidden inline XBRL block (ix:header) or SEC
  wrapper lines (<DOCUMENT>, <TYPE> ... <TEXT>), one line for each
  block (paragraph, table cell), and one space for each run of spaces. A .txt document is read as text.
- The items come from the "Item n.nn" headings. When the headings do not give the item codes of filings.filings
  (rule E2), the filing gives one row with code None and the full text, and a warning with the accession: no text is
  lost.
- The type of an exhibit comes from the filing header, not from its file name (rule E3). SEC has no header page for
  some old 8-Ks (AAPL 2008 and 2010), and it can stay busy after the retries for one (WMT 2006): such a filing gives
  its item rows only, and the call gives a warning with the accession (nothing is cached: a later call tries again).
- A paper filing (an accession 9999999997-..., a link to a .paper file) has no document at SEC: it gives no row, and
  the call gives a warning with the accession.
- Codes before 2004-08-23 are the old codes "1" to "13", as filed. The function does not change them (rule E4).
- A filing that a rule refuses raises ValueError with the rule id and the accession, for the whole call.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import html
import re
import warnings
from functools import partial
from html.parser import HTMLParser

from arora_data import _readers, _sec, usa_filings, usa_industry
from arora_data.catalog import _Row
from arora_data.dates import today_et

_FORMS = ["8-K", "8-K/A"]
_CODE = re.compile(r"\d{1,2}(?:\.\d{2})?", re.ASCII)  # "2.02", and an old code "5" (E4)
_HEADING = re.compile(r"^item\s+(\d{1,2}(?:\.\d{2})?)\b[\s.:-]*(.*)$", re.IGNORECASE | re.MULTILINE)
_SIGNATURE = re.compile(r"^signatures?\b", re.IGNORECASE | re.MULTILINE)
# E5: a document in the folder of its accession, or the folder (630 rows up to 2000: then the full submission text).
_DOCUMENT = re.compile(r"https://www\.sec\.gov/Archives/edgar/data/(\d{1,10})/(\d{18})/([\w.-]+\.(?:html?|txt))?",
                       re.ASCII | re.IGNORECASE)
_ENTRY = re.compile(r"^<DOCUMENT>\n<TYPE>([^\n]*)\n<SEQUENCE>\d+\n<FILENAME>([^\n]*)\n(?:<DESCRIPTION>([^\n]*)\n)?",
                    re.MULTILINE)
_SKIP = frozenset({"title", "script", "style", "ix:header"})
# The SGML lines before the text of a document: <DOCUMENT>, <TYPE>EX-99.1 ... <TEXT>. In a full submission text, also
# the SEC header before them (the PEM block, <SEC-DOCUMENT> or <IMS-DOCUMENT>, <SEC-HEADER> or <IMS-HEADER>).
_WRAPPER = re.compile(r"\A\s*(?:(?:-----BEGIN PRIVACY|<(?:SEC|IMS)-(?:DOCUMENT|HEADER)>).*?)?<DOCUMENT>.*?<TEXT>",
                      re.DOTALL)
_END = re.compile(r"^</TEXT>$", re.MULTILINE)  # of the main document in a full submission text
_BLOCK = frozenset({"br", "p", "div", "table", "tr", "td", "th", "li", "h1", "h2", "h3", "h4", "h5", "h6", "hr"})


class ReportPart(_Row):
    """One item or one EX-99 exhibit of an SEC Form 8-K or 8-K/A."""

    ticker: str
    accession_number: str
    form: str
    filed_date: dt.date
    part: str
    code: str | None
    title: str | None
    text: str
    chars: int


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP:
            self.skip += 1
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP:
            self.skip = max(self.skip - 1, 0)
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.parts.append(data)


def _text(body: bytes, name: str, where: str) -> str:
    """E1: the text of one document (.txt as text, else HTML)."""
    try:
        text = body.decode()
    except UnicodeDecodeError:
        try:
            text = body.decode("cp1252")  # older filings: Windows text
        except UnicodeDecodeError as e:
            raise ValueError(f"E1 {where}: {name} is not UTF-8 or Windows text: {e}") from None
    text = _WRAPPER.sub("", text, count=1)
    if not name.lower().endswith(".txt"):
        parser = _Text()
        parser.feed(text)
        parser.close()
        if parser.skip:  # an open tag would hide all later text: refuse, not cached (T8)
            raise ValueError(f"E1 {where}: {name} has an open title, style, script or ix:header tag")
        text = "".join(parser.parts)
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def _exhibits(body: bytes, where: str) -> list[tuple[str, str, str | None]]:
    """E3: (type, file name, description) of each EX-99 document of the filing header."""
    entries = _ENTRY.findall(html.unescape(body.decode("latin-1")))
    if not entries:
        raise ValueError(f"E3 {where}: the filing header lists no document")
    kept = [(kind, name, about or None) for kind, name, about in entries if kind.startswith("EX-99")]
    for _, name, _ in kept:
        if not name.lower().endswith((".htm", ".html", ".txt")):  # E1: no call for a PDF or an image
            raise ValueError(f"E1 {where}: {name} is not HTML or text")
    return kept


def _items(text: str, codes: list[str] | None, where: str) -> list[tuple[str | None, str | None, str]]:
    """E2: (code, title, text) of each item, or one (None, None, the full text) when the headings are not the codes."""
    end = _END.search(text)  # an attached exhibit can have its own "Item" headings
    main = text[:end.start()] if end else text
    found = list(_HEADING.finditer(main))
    got = [m[1] for m in found]
    same = len(got) == len(set(got)) and set(got) == set(codes or [])
    if not same:
        warnings.warn(f"E2 {where}: the item headings {got} are not the items {codes} of filings.filings; "
                      "one row with the full text", stacklevel=2)
    if not same or not found:
        return [(None, None, text)]
    ends = [m.start() for m in found[1:]]
    last = _SIGNATURE.search(main, found[-1].end())
    ends.append(last.start() if last else len(main))
    return [(m[1], m[2] or None, main[m.end():stop].strip()) for m, stop in zip(found, ends, strict=True)]


def _documents(rows: list[dict]) -> list[dict]:
    """The rows with a document: a paper filing gives no row and a warning with its accession."""
    if paper := [r["accession_number"] for r in rows if r["url"].endswith(".paper")]:
        warnings.warn(f"{len(paper)} paper filings have no document at SEC, thus no row: {', '.join(paper)}",
                      stacklevel=3)
    return [r for r in rows if not r["url"].endswith(".paper")]


def _document(row: dict) -> str:
    """E5: the file name of the main document (the full submission text for a link to the folder)."""
    acc = row["accession_number"]
    url = _DOCUMENT.fullmatch(row["url"])
    if url is None or url[2] != acc.replace("-", "") or int(url[1]) != int(row["cik"]):
        raise ValueError(f"E5 {acc}: the filing URL is not a document of this accession: {row['url']}")
    return url[3] or f"{acc}.txt"


async def _main(row: dict) -> str | None:
    """E5: the text of the main document. When SEC does not serve the stored link now (an old document name), the
    full submission text {accession}.txt. None, with a warning, when SEC has neither."""
    acc, cik = row["accession_number"], row["cik"]
    for name in dict.fromkeys([_document(row), f"{acc}.txt"]):  # the full submission text once
        try:
            return await _sec.get(_sec.archives_url(cik, acc, name), partial(_text, name=name, where=acc))
        except _sec.SecNotFound:
            continue
    warnings.warn(f"E5 {acc}: SEC has no file for this filing (the stored link and the full submission text): no row",
                  stacklevel=3)
    return None


async def _filing(ticker: str, row: dict, exhibits: bool) -> list[ReportPart]:
    acc, cik = row["accession_number"], row["cik"]
    base = {"ticker": ticker, "accession_number": acc, "form": row["form"], "filed_date": row["filed_date"]}
    if (main := await _main(row)) is None:
        return []
    parts = [ReportPart(**base, part="item", code=code, title=title, text=text, chars=len(text))
             for code, title, text in _items(main, row["items"], acc)]
    if not exhibits:
        return parts
    try:
        listed = await _sec.get(_sec.archives_url(cik, acc, f"{acc}-index-headers.html"),
                                lambda body: _exhibits(body, acc))
    except _sec.SecNotFound:
        warnings.warn(f"E3 {acc}: SEC has no filing header for the exhibit types (older filings): no exhibit rows for "
                      "this filing", stacklevel=2)
        return parts
    except _sec.SecUnavailable:  # T5 or T9 after the retries; nothing is cached
        warnings.warn(f"E3 {acc}: SEC was busy or not reachable for the filing header (after the retries): no "
                      "exhibit rows for this filing; a later call tries again", stacklevel=2)
        return parts
    for kind, file, about in listed:
        text = await _sec.get(_sec.archives_url(cik, acc, file), partial(_text, name=file, where=acc))
        parts.append(ReportPart(**base, part="exhibit", code=kind, title=about, text=text, chars=len(text)))
    return parts


async def usa_current_reports(ticker: str, start: dt.date, end: dt.date | None = None, items: list[str] | None = None,
                          exhibits: bool = True) -> list[ReportPart]:
    """The items and EX-99 exhibits of the SEC Forms 8-K and 8-K/A of one company, filed from start to end (default:
    today in US/Eastern), oldest filing first. Source: SEC EDGAR, at call time.

    ticker is a ticker of a company at SEC, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B").
    items (for example ["2.02"]) keeps the filings that have one of these item codes; the codes come from
    filings.filings, thus this filter sends no SEC call. exhibits=False gives the items only (1 SEC call for each
    filing, not 3 or more). An unknown ticker or a bad item code raises ValueError.

    The content comes from SEC: set ARORA_SEC_USER_AGENT first (README). The first call takes about 0.1-0.3 s for each
    filing, the next call for the same dates takes no SEC call (the disk cache). A filing that a cleaning rule refuses
    raises ValueError with the rule id and the accession. A filing whose headings are not its item codes gives one
    row with code None and a warning (rule E2). An old 8-K with no header page at SEC gives its items only, and a paper
    filing gives no row: each gives a warning with the accession.

    Known limits, from a test of 100 filings over the full history of 10 companies (2026-12-20):
    - 50 filings, all from April 2014 or before, have no header page at SEC: they give no exhibit rows.
    - The headings give the item codes in 95 of 98 filings. The other 3 give one row with code None.
    - 2 filings stopped the call then: SEC did not serve the stored link of one, and stayed busy for the header page of the
      other. Now the first case reads the full submission text, and the second gives the items only, with a warning.

    When a ticker goes to another company, the filings of both companies can come under it, and a row does not show the
    company. When the filings of the call have more than one CIK, one warning names the CIKs: this can be one company
    with a new CIK or 2 companies. usa_filings() gives the CIK of each accession number.
    """
    end = end or today_et()
    _readers._check_range(start, end)
    asked = None
    if items is not None:
        good = all(isinstance(c, str) and _CODE.fullmatch(c.strip()) for c in items)
        if isinstance(items, str) or not items or not good:
            raise ValueError(f"items {items!r}: give a list of item codes, for example ['2.02', '9.01']")
        asked = {c.strip() for c in items}
    company = await usa_industry.usa_industry(ticker)
    rows = _documents([r for r in await usa_filings._filings(company.ticker, start, end, _FORMS)
                       if asked is None or asked & set(r["items"] or [])])
    if len(ciks := sorted({r["cik"] for r in rows})) > 1:
        warnings.warn(f"the filings of {company.ticker} have {len(ciks)} CIKs ({', '.join(ciks)}): one company with a "
                      "new CIK, or different companies; usa_filings() gives the CIK of each accession number",
                      stacklevel=2)

    # 4 = the open calls of _sec: no filing waits in a thread, thus after a refusal no more call starts (Q5).
    gate = asyncio.Semaphore(4)
    refused: list[str] = []  # the accession of the first refusal

    for row in rows:  # E5 for each filing before any SEC call
        _document(row)

    async def one(row: dict) -> list[ReportPart]:
        async with gate:
            if refused:
                return []
            try:
                return await _filing(company.ticker, row, exhibits)
            except Exception:
                refused.append(row["accession_number"])
                raise

    done = await asyncio.gather(*(one(r) for r in rows))
    return [part for parts in done for part in parts]
