"""The securities that each company registers under Section 12(b) (shares, notes, preferred shares, units, warrants), as
of a date: the table on the cover page of its last Form 10-K, 10-Q or 20-F. Source: SEC EDGAR, at call time.

The information on the SEC web site is public information: a user can copy and distribute it without the permission of
the SEC. arora_data has no affiliation with the SEC, and the SEC does not endorse it.

How a call works:
- The company is the one that has the ticker now (usa_industry()). The report comes from filings.filings: the last 10-K,
  10-Q or 20-F (or 10-KT, 10-QT) that this company filed on or before the date, under any of its tickers. An amended
  report (10-K/A, 10-Q/A, 20-F/A) is not used.
- When this company has no report on or before the date, the call takes the last report of another CIK under the ticker,
  with one warning. It can be the same company before a change of its CIK, or another company that had the ticker.
- One SEC call reads the small cover page of this report (R1.htm, about 6 KB). It holds the cover as tagged data. The
  file stays in the disk cache (_sec.py), thus a second call for the same report sends no SEC call. A page with no
  tag of a cover page raises SecError, and it does not stay in the cache.

The rules:
- The list is the list of that report. A security that is new, repaid or removed after it shows only in the next
  report: after about 3 months for a company with 10-Qs, and after up to a year for a company with 20-Fs.
- This is no full list of the debt of a company. It holds only the securities that are registered on an exchange. Most
  bonds and all bank loans are not on an exchange, thus they are not in the list.
- Form 40-F (many large companies of Canada) is not used. A company with no other report raises ValueError. A company
  that filed a 10-K, 10-Q or 20-F before gives the list of that old report, with a warning after 400 days.
- SEC started the tagged cover page in 2019, first for the large companies. A report with no such cover page raises
  ValueError. The function does not read the text of an older cover page.
- title, symbol and exchange are as the company tagged them. symbol is None when the company gives none, for example
  for many notes. The exchange is the short name of SEC, for example "NASDAQ" or "NYSE". A symbol can have another
  spelling than the ticker (no hyphen), and a note can have the symbol of the common stock. A security with two
  exchanges has two rows.
- A group can file one report for several companies. subsidiary is the name of the company that has the security, when
  the report gives it to a subsidiary of the group. It is None when the report names no subsidiary for the security; it
  can still be of a subsidiary.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import html
import re
import warnings

from arora_data import _sec, usa_industry
from arora_data._readers import _read
from arora_data.catalog import _Row
from arora_data.dates import today_et

_FORMS = ["10-K", "10-KT", "10-Q", "10-QT", "20-F"]
_FIRST = dt.date(2019, 1, 1)     # no report before this date has a tagged cover page
_OLD = dt.timedelta(days=400)    # a 20-F comes once a year
# The reports of the company under each of its tickers, and those of another CIK under the ticker of the call.
_REPORTS_SQL = """
SELECT cik, form_type AS form, filed_date, period_of_report, accession_number, is_xbrl
  FROM filings.filings
 WHERE ticker = ANY(array_append((SELECT tickers FROM filings.sec_companies WHERE cik = $2), $1))
   AND (ticker = $1 OR cik = $2) AND filed_date >= $3 AND filed_date <= $4 AND form_type = ANY($5)
 ORDER BY filed_date, accession_number
"""
_ROW = re.compile(r"<tr\b.*?</tr>", re.DOTALL)
# The label of a row: its tag, or an axis and its member ("dei_LegalEntityAxis=so_GeorgiaPowerMember").
_LABEL = re.compile(r"""<td class="pl.*?'defref_([\w.-]+)(=[^']*)?'.*?>(.*?)</a>""", re.DOTALL)
_CELL = re.compile(r'<td class="(?:text|nump?)"[^>]*>(.*?)</td>', re.DOTALL)
_TITLE, _SYMBOL, _EXCHANGE = "dei_Security12bTitle", "dei_TradingSymbol", "dei_SecurityExchangeName"


class CompanyNote(_Row):
    """One security that a company registers under Section 12(b), from the cover page of one report."""

    ticker: str
    title: str
    symbol: str | None
    exchange: str | None
    subsidiary: str | None
    form: str
    filed_date: dt.date
    accession_number: str


def _text(cell: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", cell)).split())


def _cover(body: bytes) -> list[dict[str, str | None]] | None:
    """The 12(b) table of R1.htm: title, symbol, exchange and subsidiary. None when the page has no such table. A page
    with no tag of a cover raises: _sec.get() does not keep it (T8).

    The rows of one security follow the row of its member. The value of a member can also stand in its own column."""
    if b"defref_dei_" not in body:
        raise _sec.SecError("SEC sent a page that is not a tagged cover page")
    found: list[dict[str, str | None]] = []
    group: dict[int, dict[str, str]] = {}
    subsidiary = None

    def close() -> None:
        found.extend({"title": tags[_TITLE], "symbol": tags.get(_SYMBOL), "exchange": tags.get(_EXCHANGE),
                      "subsidiary": subsidiary} for tags in group.values() if _TITLE in tags)

    for row in _ROW.findall(body.decode("utf-8")):
        label = _LABEL.search(row)
        if label is None:
            continue
        tag, member, name = label.groups()
        if member:
            close()
            group = {}
            subsidiary = _text(name).split(" | ")[0].removesuffix(" [Member]") if tag == "dei_LegalEntityAxis" else None
            continue
        for column, cell in enumerate(_CELL.findall(row)):
            if value := _text(cell):
                group.setdefault(column, {})[tag] = value
    close()
    return found or None


async def usa_company_notes(ticker: str, date: dt.date | None = None) -> list[CompanyNote]:
    """The securities that one company registers under Section 12(b) as of date (default: today in US/Eastern), in the
    order of the cover page of its last 10-K, 10-Q or 20-F filed on or before date. Source: SEC EDGAR, at call time.

    ticker is a ticker of a company at SEC, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B").
    Each row gives the form, the filing date and the accession number of the report. The call gives a warning when the
    report is more than 400 days older than date, when it is of another CIK than the company that has the ticker now,
    and when the ticker can be an old one (the note of usa_industry()).

    The cover page comes from SEC: set ARORA_SEC_USER_AGENT first (README). One SEC call for each report that is not in
    the disk cache.

    An unknown ticker, no report from 2019 to date, and a report with no tagged table raise ValueError.
    """
    date = date or today_et()
    company = await usa_industry.usa_industry(ticker)
    reports = await _read(_REPORTS_SQL, company.ticker, company.cik, _FIRST, date, _FORMS)
    if not reports:
        raise ValueError(f"{company.ticker} has no 10-K, 10-Q or 20-F filed from {_FIRST} to {date}")
    own = [r for r in reports if r["cik"] == company.cik]
    report = max(own or reports, key=lambda r: (r["filed_date"], r["period_of_report"] or dt.date.min))
    form, filed, acc = report["form"], report["filed_date"], report["accession_number"]
    rows = None
    if report["is_xbrl"]:
        with contextlib.suppress(_sec.SecNotFound):  # the same as a report with no tagged cover page
            rows = await _sec.get(_sec.archives_url(report["cik"], acc, "R1.htm"), _cover)
    if rows is None:
        raise ValueError(f"the last report of {company.ticker} on {date} ({form}, filed {filed}, {acc}) has no tagged "
                         "list of its securities on the cover page")
    if not own:
        warnings.warn(f"the last report of {company.ticker} on {date} is of CIK {report['cik']}, and not of CIK "
                      f"{company.cik}, which has the ticker now: the same company before a change of its CIK, or "
                      "another company", stacklevel=2)
    if company.note:
        warnings.warn(company.note, stacklevel=2)
    if date - filed > _OLD:
        warnings.warn(f"the last report of {company.ticker} on {date} is a {form} filed {filed}", stacklevel=2)
    return [CompanyNote(ticker=company.ticker, form=form, filed_date=filed, accession_number=acc, **r) for r in rows]
