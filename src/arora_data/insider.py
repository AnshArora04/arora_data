"""The insider trades and holdings of each company: the lines of its SEC Forms 3, 4 and 5 (Table I, the shares, and
Table II, the options and other derivatives), with the reporting owners and the footnotes. Source: SEC EDGAR, at
call time (the main repo does not store the content of these forms).

The information on the SEC web site is public information: a user can copy and distribute it without the permission of
the SEC. arora_data has no affiliation with the SEC, and the SEC does not endorse it.

How a call works (reports/functions_onDemand_2026-12-18/PLAN.md, sections 1.1 and 3):
- The filing list of Forms 4 and 4/A comes from filings.filings (as usa_filings() gives it). filings.filings has no Forms
  3, 3/A, 5 or 5/A: their list comes from the SEC filing list of the company (the submissions JSON, kept for the day
  in the disk cache, _sec.filing_index). It is read for the CIK of the ticker (usa_industry()) and for each other CIK of
  the ticker in filings.filings (a ticker that changed its CIK, such as XOM), with or without form. Another CIK with no
  stored filing in the last 90 days counts to the day before the first stored filing of the next CIK that starts after
  its last stored filing (with no such CIK, to its own last stored filing), because another company can have the ticker
  after it. Thus a Form 3 or 5 that it files later does not come. An active one counts to end (EQR has 2). A filing in
  the lists of 2 CIKs comes once.
- Known limit: when the stored filings of an old CIK that is not active overlap in time with the next CIK (NVRI and CLBK
  have 2 such CIKs), a later Form 3 or 5 of the old one can be missing.
- Known limit: when a ticker goes to another company, the filings of the old company can come under it for some months.
  SATS was EchoStar before, and filings.filings has EchoStar filings under SATS to 2026-11-09. issuer_cik and issuer_name
  show the company.
- A ticker of filings.sec_companies with no filing in filings.filings (most are preferred shares and notes) has no list
  of Forms 4 and 4/A: a call that asks for them, also with no form, raises ValueError.
- The content of each filing is its XML at SEC: one call for each filing, at most 10 calls per second, then kept in
  the disk cache (_sec.py). An SEC filing never changes, thus a second call for the same dates sends no call. A first
  call for a long history takes minutes: the 1,376 Form 4s of AAPL (2003-2026) took about 2.3 minutes.
- The parser is the main repo's parser (_form345.py) with its rules C1-C9 and C12. A rule that fails raises
  ValueError for the whole call, with the rule id and the accession. No filing is dropped in silence.

The functions give the rows as SEC sends them, with these rules:
- One row for each line, in the order of the filing: Table I transactions, Table I holdings, Table II transactions,
  Table II holdings (kind, and line_no from 1 in each kind). A filing with no lines (a Form 3 with no securities
  owned) gives one row with kind None, so that the filing stays visible. The filing columns repeat on each row.
- owners: the reporting owners in the filing order (the main owner is usually first), with their roles.
- Each filing is a row as filed: a 4/A is a filing of its own, with date_of_orig_sub. Nothing is merged or dropped.
- issuer_cik is the issuer of the XML. A "4" under a ticker can be a trade in the stock of another company, when the
  company of the ticker is a reporting owner (GE's Form 4s for GEHC shares): then as_owner is True (rule I1).
- The numbers are Decimal, exact as in the XML (the SEC data sets round them to 2 decimals; this function does not).
- footnotes: the footnote texts of the line, by field ({"price": ["..."], "coding": ["..."]}). A footnote that no line
  of the filing uses is under the key "filing" on each row of that filing.
- filed_date is the SEC filing date of filings.filings or of the SEC filing list: the XML has no filing date.
- About 12k filings of 2003 have no XML document at SEC (a .txt or .htm file). A call whose dates hold one raises
  ValueError (rule I2) with the number of such filings and the first one. Use a later start.
"""
from __future__ import annotations

import asyncio
import datetime as dt
from decimal import Decimal

from arora_data import _form345, _readers, _sec, usa_filings, usa_industry
from arora_data.catalog import _Row
from arora_data.dates import today_et

_STORED = ("4", "4/A")                  # filings.filings holds these forms
_LISTED = frozenset({"3", "3/A", "5", "5/A"})  # these come from the SEC filing list (Q1)
_ACTIVE = dt.timedelta(days=90)  # another CIK of the ticker with a stored filing in this time is active


class InsiderOwner(_Row):
    """One reporting owner of a filing."""

    cik: str
    name: str | None
    is_director: bool
    is_officer: bool
    is_ten_pct_owner: bool
    is_other: bool
    officer_title: str | None
    other_text: str | None


class InsiderTrade(_Row):
    """One line of an SEC Form 3, 4 or 5.

    - kind: nonderiv_trans (a transaction in shares), nonderiv_holding (shares held, no transaction), deriv_trans (a
      transaction in derivatives, such as options or stock units), deriv_holding (derivatives held, no transaction), or
      None for a filing with no lines.
    - line_no: the number of the line in the filing, from 1 for each kind.
    - trans_date, trans_code: the date and the SEC code of the transaction. None for a holding.
    - shares: the number in the transaction (derivatives on a deriv_trans line). None for a holding, and when the filing
      gives only a value (total_value).
    - price: the price of one share or one derivative. None for a holding, and when the filing gives no price (a footnote
      usually gives the reason).
    - acquired_disposed: A = acquired (in), D = disposed of (out). None for a holding. Not the codes A and D below.
    - shares_after: the number held after the transaction (derivatives on a deriv_* line), for this line of ownership
      only (direct_indirect), not the total of the person. None when the filing gives no number.

    trans_code: P open market or private purchase; S open market or private sale; V reported early, voluntarily; A grant
    or award; D sale or return to the company; F shares withheld or given for tax or the exercise price; I discretionary
    transaction (plan); M exercise or conversion of a derivative (also a vested stock unit); C conversion of a
    derivative; E expiration of a short derivative position; H expiration or cancellation of a long derivative position
    with value received; O exercise of an out-of-the-money derivative; X exercise of an in-the-money or at-the-money
    derivative; G gift; L small acquisition; W will or inheritance; Z deposit into or withdrawal from a voting trust;
    J other (see the footnote); K equity swap; U tender of shares in a change of control.
    """

    ticker: str
    accession_number: str
    form: str
    filed_date: dt.date
    period_of_report: dt.date | None
    date_of_orig_sub: dt.date | None
    issuer_cik: str
    issuer_name: str | None
    issuer_symbol: str | None
    as_owner: bool
    owners: list[InsiderOwner]
    aff10b5one: bool | None
    not_subject_sec16: bool | None
    no_securities_owned: bool | None
    kind: str | None
    line_no: int | None
    security_title: str | None
    trans_date: dt.date | None
    deemed_execution_date: dt.date | None
    trans_form_type: str | None
    trans_code: str | None
    equity_swap: bool | None
    timeliness: str | None
    shares: Decimal | None
    price: Decimal | None
    total_value: Decimal | None
    acquired_disposed: str | None
    conv_exercise_price: Decimal | None
    exercise_date: dt.date | None
    expiration_date: dt.date | None
    underlying_title: str | None
    underlying_shares: Decimal | None
    underlying_value: Decimal | None
    shares_after: Decimal | None
    value_after: Decimal | None
    direct_indirect: str | None
    nature_of_ownership: str | None
    footnotes: dict
    remarks: str | None


async def _index(ticker: str, cik: str, start: dt.date, end: dt.date, forms: frozenset[str]) -> list[tuple[str, str, dt.date, str]]:
    """(cik, accession_number, filed_date, filing URL) of each filing, oldest first."""
    ciks = await usa_filings._ciks(ticker)
    entries: dict[str, tuple[str, str, dt.date, str]] = {}  # by accession: SEC lists one filing under each of its CIKs
    if stored := [f for f in _STORED if f in forms]:
        if not ciks:
            raise ValueError(f"filings.filings has no filing of {ticker}, thus Forms 4 and 4/A are not available: use "
                             "form='3', '3/A', '5' or '5/A', or another ticker of the company")
        for r in await usa_filings._filings(ticker, start, end, stored):
            entries[r["accession_number"]] = r["cik"], r["accession_number"], r["filed_date"], r["url"]
    if listed := forms & _LISTED:
        # An old CIK counts to the day before the first stored filing of the next CIK (to its own last one if there is
        # no next CIK): after it, another company can have the ticker.
        old = {c: min((first - dt.timedelta(1) for first, _ in ciks.values() if first > last), default=last)
               for c, (_, last) in ciks.items() if c != cik and today_et() - last > _ACTIVE}
        for each in [cik, *sorted(ciks.keys() - {cik})]:
            until = min(end, old.get(each, end))
            if start <= until:
                for f in await _sec.filing_index(each, start, until, listed):
                    entries.setdefault(f.accession_number, (f.cik, f.accession_number, f.filed_date, f.url))
    return sorted(entries.values(), key=lambda e: (e[2], e[1]))


def _rows(ticker: str, cik: str, filing: _form345.InsiderFiling) -> list[InsiderTrade]:
    """I1, and one row for each line (one row with kind None for a filing with no lines)."""
    owner_ciks = {o.owner_cik for o in filing.owners}
    if filing.issuer_cik != cik and cik not in owner_ciks:
        raise ValueError(f"I1 {filing.accession_number}: CIK {cik} of {ticker} is neither the issuer "
                         f"({filing.issuer_cik}) nor a reporting owner")
    texts = {n.footnote_id: n.text for n in filing.footnotes}
    used = {i for line in filing.lines for ids in line.footnote_refs.values() for i in ids}
    unused = [texts[i] for i in texts if i not in used]
    base = {
        "ticker": ticker, "accession_number": filing.accession_number, "form": filing.form_type,
        "filed_date": filing.filed_date, "period_of_report": filing.period_of_report,
        "date_of_orig_sub": filing.date_of_orig_sub, "issuer_cik": filing.issuer_cik,
        "issuer_name": filing.issuer_name, "issuer_symbol": filing.issuer_symbol,
        "as_owner": filing.issuer_cik != cik,
        "owners": [InsiderOwner(cik=o.owner_cik, name=o.owner_name, is_director=o.is_director,
                                is_officer=o.is_officer, is_ten_pct_owner=o.is_ten_pct_owner, is_other=o.is_other,
                                officer_title=o.officer_title, other_text=o.other_text) for o in filing.owners],
        "aff10b5one": filing.aff10b5one, "not_subject_sec16": filing.not_subject_sec16,
        "no_securities_owned": filing.no_securities_owned, "remarks": filing.remarks}
    empty = dict.fromkeys(set(InsiderTrade.model_fields) - set(base) - {"footnotes"})
    rows = []
    lines: list[_form345.InsiderLine | None] = [*filing.lines] or [None]
    for line in lines:
        values = line.model_dump(exclude={"footnote_refs"}) if line else {}
        notes = {k: [texts[i] for i in ids] for k, ids in line.footnote_refs.items()} if line else {}
        if unused:
            notes["filing"] = unused
        rows.append(InsiderTrade(**{**empty, **values, **base, "footnotes": notes}))
    return rows


async def usa_insider_trades(ticker: str, start: dt.date, end: dt.date | None = None,
                         form: str | None = None) -> list[InsiderTrade]:
    """The lines of the SEC Forms 3, 4 and 5 of one company, filed from start to end (default: today in US/Eastern),
    oldest filing first. Source: SEC EDGAR, at call time.

    ticker is a ticker of a company at SEC, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B").
    form (for example "4" or "4/A"; any case) keeps only the filings of that form: "3", "3/A", "4", "4/A", "5" or
    "5/A". An unknown ticker or form raises ValueError, and so does Form 4 (or no form) for a ticker with no stored
    filing. The filings under an earlier CIK of the ticker come too, to the first filing of the next CIK (see the module
    text).

    The content comes from SEC: set ARORA_SEC_USER_AGENT first (README). The first call for a long history takes
    minutes (about 0.1 s for each filing), the next call for the same dates takes about 1 s (the disk cache). A filing
    that a cleaning rule refuses, a filing with no XML at SEC (2003) and a filing whose CIK is neither the issuer nor
    a reporting owner raise ValueError with the rule id and the accession.
    """
    end = end or today_et()
    _readers._check_range(start, end)
    picked = form.strip().upper() if isinstance(form, str) else None
    if form is not None and picked not in _form345.FORMS:
        raise ValueError(f"form {form!r}: use one of {', '.join(sorted(_form345.FORMS))}")
    company = await usa_industry.usa_industry(ticker)
    index = await _index(company.ticker, company.cik, start, end, frozenset({picked}) if picked else _form345.FORMS)
    urls = [_form345.raw_xml_url(url) for _, _, _, url in index]
    if missing := [acc for (_, acc, _, _), url in zip(index, urls, strict=True) if url is None]:
        raise ValueError(f"I2: {len(missing)} filings of {company.ticker} from {start} to {end} have no XML document "
                         f"at SEC (the first: {missing[0]}). Use a start after its filing date.")
    for (_, acc, _, _), url in zip(index, urls, strict=True):
        if url is not None and url.split("/")[-2] != acc.replace("-", ""):
            raise ValueError(f"I3 {acc}: the filing URL is of another accession: {url}")

    # 4 = the open calls of _sec: no filing waits in a thread, thus after a refusal no more call starts (Q5).
    gate = asyncio.Semaphore(4)
    refused: list[str] = []  # the accession of the first refusal

    async def one(cik: str, acc: str, filed: dt.date, url: str) -> list[InsiderTrade]:
        async with gate:
            if refused:
                return []
            try:
                filing = await _sec.get(url, lambda body: _form345.parse_form345_xml(
                    body, accession_number=acc, filed_date=filed))
                return _rows(company.ticker, cik.zfill(10), filing)
            except Exception:
                refused.append(acc)
                raise

    done = await asyncio.gather(*(one(cik, acc, filed, url) for (cik, acc, filed, _), url
                                  in zip(index, urls, strict=True) if url is not None))
    return [row for rows in done for row in rows]
