"""The numbers that a company tags in its SEC filings (XBRL): every value of the SEC companyfacts JSON (10-K, 10-Q, 20-F,
40-F, 8-K and other forms with XBRL), with its accession. SEC calls each tagged number a fact. Source: SEC EDGAR, at call
time (the main repo does not store them).

The information on the SEC web site is public information: a user can copy and distribute it without the permission of
the SEC. arora_data has no affiliation with the SEC, and the SEC does not endorse it.

How a call works (reports/functions_onDemand_2026-12-18/PLAN.md, sections 1.2, 2.1 and 3):
- One SEC call for each company: data.sec.gov/api/xbrl/companyfacts/CIK##########.json, for the CIK of the ticker
  (usa_industry()). It is kept in the disk cache (_sec.py) until filings.filings has a newer filing with XBRL for that CIK
  (one indexed read); a CIK with no such filing gets a new file each day. Thus a second call sends no SEC call.
  Limit: a fact from a form that does not change the key (a DEF 14A or a 424B2), or an SEC update of the file after
  the key changed, comes only with the next filing with XBRL of that CIK, or with the next call after clear_sec_cache().
- The file holds the facts of the standard taxonomies (us-gaap, ifrs-full, dei, srt, the ecd totals and others) for
  the whole company. It does not hold segments (dimensions), custom tags or text blocks.

The function gives the rows as SEC sends them, with these rules:
- One row for each value, in the order of the file (taxonomy, tag, unit, then SEC's order). A value repeats in later
  filings as a comparative, and each repeat is a row with its own accession: the first-reported value and the latest
  value are both there (point-in-time use). Nothing is merged or dropped, also when one accession gives the same fact
  2 times (rule X5).
- value is Decimal, exact as in the file (rule X1). start is None for an instant (a balance, a share count).
- fiscal_year and fiscal_period are SEC's fy and fp: the fiscal year and period of the filing, not of the value.
  frame is SEC's calendar frame (for example CY2020Q2 or CY2021Q1I). SEC gives each frame to one fact only (the
  latest filed fact for that period); the other facts of the period have frame None. A frame can move to a newer
  fact when the company files again.
- A file that a rule refuses raises ValueError with the rule id and the CIK (X1-X4, X7), and it is not cached.

With quote (a currency that forex() can price), 3 more fields are set and value stays as filed:
- quote_value is value times forex(currency, quote) at the close of end, or of the latest earlier day, for at most 7
  days; quote_date names that day. The currency is the unit ("EUR"), or its first part for an amount for each share
  ("EUR/shares"). A fact already in quote keeps its value, with quote_date None.
- A converted quote_value has 12 significant digits, as forex(). value has all the digits of the file.
- Limit: a flow (for example the revenue of a year) is also converted at the close of its last day. A company
  converts a flow at the average rate of the period, thus its own figure in that currency is different.
- A fact in another unit ("shares", "pure", "USD/warrant", "TWD/EUR") is no amount to convert: the 3 fields are None.
- A fact with no such rate, or in a currency that forex() cannot price, has quote_value None, and the call gives a
  warning. Each unit of 3 capital letters counts as a currency, thus a unit such as "BOE" (barrels of oil
  equivalent) also gives the warning.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from decimal import Decimal
from typing import Any

from arora_data import _fxconv, _sec, forex, usa_industry
from arora_data._readers import _read
from arora_data.catalog import _Row
from arora_data.dates import today_et

_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
_ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}", re.ASCII)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)
_MONEY = re.compile(r"([A-Z]{3})(?:/shares)?")  # the units of an amount: "EUR", "EUR/shares"
_AMOUNTS = _fxconv.Amounts(("quote_value",), currency="_currency", day="end", until="end", lost="quote_value",
                           unknown="are in a unit that forex() cannot price")

# The newest filing with XBRL of one CIK under its ticker: the version of its companyfacts file in the cache.
_NEWEST_XBRL_SQL = """
SELECT accession_number FROM filings.filings
 WHERE ticker = $1 AND cik = $2 AND is_xbrl
 ORDER BY filed_date DESC, accession_number DESC
 LIMIT 1"""


class FilingNumber(_Row):
    """One number of the SEC companyfacts JSON (an XBRL fact), as one filing gives it."""

    ticker: str
    cik: str
    taxonomy: str
    tag: str
    label: str | None
    unit: str
    start: dt.date | None
    end: dt.date
    value: Decimal
    accession_number: str
    fiscal_year: int | None
    fiscal_period: str | None
    form: str
    filed_date: dt.date
    frame: str | None
    quote_value: Decimal | None = None  # value in quote; None with no quote
    quote: str | None = None
    quote_date: dt.date | None = None


async def _newest_xbrl(ticker: str, cik: str) -> str | None:
    rows = await _read(_NEWEST_XBRL_SQL, ticker, cik)
    return rows[0]["accession_number"] if rows else None


def _date(value: Any, rule: str, where: str) -> dt.date:
    """X2: an ISO date."""
    try:
        if isinstance(value, str) and _DATE.fullmatch(value):
            return dt.date.fromisoformat(value)
    except ValueError:
        pass
    raise ValueError(f"{rule} {where}: date {value!r}")


def _text(value: Any, name: str, where: str) -> str | None:
    """X7: a text or None."""
    if value is not None and not isinstance(value, str):
        raise ValueError(f"X7 {where}: {name} {value!r}")
    return value


def _fact(f: dict[str, Any], where: str) -> dict[str, Any]:
    value = f.get("val")
    if isinstance(value, bool) or not isinstance(value, int | Decimal):  # X1: NaN comes as the text "NaN"
        raise ValueError(f"X1 {where}: value {value!r} is not a number")
    accession, form = f.get("accn"), f.get("form")
    if not isinstance(accession, str) or not _ACCESSION.fullmatch(accession):
        raise ValueError(f"X4 {where}: accession {accession!r}")
    if not isinstance(form, str) or not form:
        raise ValueError(f"X4 {where}: form {form!r}")
    year = f.get("fy")
    if year is not None and (isinstance(year, bool) or not isinstance(year, int)):  # X7: 2021.0 comes as a Decimal
        raise ValueError(f"X7 {where}: fy {year!r}")
    start = f.get("start")
    return {"start": None if start is None else _date(start, "X2", where), "end": _date(f.get("end"), "X2", where),
            "value": Decimal(value), "accession_number": accession, "fiscal_year": year,
            "fiscal_period": _text(f.get("fp"), "fp", where), "form": form,
            "filed_date": _date(f.get("filed"), "X2", where), "frame": _text(f.get("frame"), "frame", where)}


def _parse(body: bytes, cik: str) -> list[dict[str, Any]]:
    """The whole file, X1-X7, before any filter: a refused file is not cached (T8)."""
    try:
        data = json.loads(body, parse_float=Decimal, parse_constant=str)  # X1: exact decimals
    except ValueError as e:
        raise ValueError(f"CIK {cik}: the companyfacts answer is not JSON: {e}") from None
    if not isinstance(data, dict):
        raise ValueError(f"X3 CIK {cik}: the file has no facts (a JSON {type(data).__name__})")
    if str(data.get("cik", "")).zfill(10) != cik:
        raise ValueError(f"X3 CIK {cik}: the file is for CIK {data.get('cik')!r}")
    rows = []
    try:
        for taxonomy, tags in data["facts"].items():
            for tag, about in tags.items():
                label = _text(about.get("label"), "label", f"CIK {cik}: {taxonomy} {tag}")
                for unit, values in about["units"].items():
                    for f in values:  # X5: each value is a row, also a repeat
                        fact = _fact(f, f"CIK {cik}: {taxonomy} {tag} {unit}")
                        rows.append({"taxonomy": taxonomy, "tag": tag, "label": label, "unit": unit, **fact})
    except (KeyError, AttributeError, TypeError) as e:  # another shape: no "facts" or "units", a list for a dict
        raise ValueError(f"X3 CIK {cik}: the file has no facts ({e!r})") from None
    if not rows:
        raise ValueError(f"X3 CIK {cik}: the file has no facts")
    return rows


async def _in_quote(found: list[dict[str, Any]], quote: str) -> list[dict[str, Any]]:
    """found in its order, with quote_value, quote and quote_date for each fact in a currency."""
    priced = forex._currencies(await forex._stored())
    units = {u: m[1] for u in {f["unit"] for f in found} if (m := _MONEY.fullmatch(u))}
    money = [{**f, "quote_value": f["value"], "_currency": c if (c := units[f["unit"]]) in priced else None}
             for f in found if f["unit"] in units]
    done = iter(await _fxconv.in_quote(money, quote, _AMOUNTS, "facts", stacklevel=4))
    rows = [next(done) if f["unit"] in units else f for f in found]
    return [{k: v for k, v in r.items() if k != "_currency"} for r in rows]


async def usa_filing_numbers(ticker: str, tag: str | None = None, taxonomy: str | None = None,
                             quote: str | None = None) -> list[FilingNumber]:
    """The numbers that one company tagged in its SEC filings (XBRL facts): one row for each value of its SEC companyfacts
    JSON, in the order of the file. Source: SEC EDGAR, at call time.

    ticker is a ticker of a company at SEC, for example "AAPL" or "BRK-B" (any case and spacing; "BRK.B" is "BRK-B").
    tag (for example "Revenues") and taxonomy (for example "us-gaap" or "dei") keep only those facts; they are exact
    and case-sensitive, as in the file. An unknown ticker, or a tag or taxonomy with no fact, raises ValueError.
    quote is None or a currency that forex() can price, such as "EUR": quote_value is then the value in quote at the
    close of end, also for a flow (see the module text); value stays as filed. Another quote raises ValueError before
    the SEC call.

    The content comes from SEC: set ARORA_SEC_USER_AGENT first (README). One SEC call for each company (about 0.4 s;
    a large file such as JPM's is 8 MB); the disk cache keeps it until the company files again. A company with no XBRL
    filing at SEC (most ETFs, funds and trusts) raises ValueError (rule X6). A file that a cleaning rule refuses raises
    ValueError with the rule id and the CIK.
    """
    quote = await _fxconv.check_quote(quote, "values")
    company = await usa_industry.usa_industry(ticker)
    cik = company.cik
    version = await _newest_xbrl(company.ticker, cik) or today_et().isoformat()
    try:
        found = await _sec.get(_URL.format(cik=cik), lambda body: _parse(body, cik), version)
    except _sec.SecNotFound:
        raise ValueError(f"X6: no XBRL facts at SEC for CIK {cik} ({company.ticker}): SEC has no companyfacts file "
                         "for it (no 10-K, 10-Q, 20-F or 40-F with XBRL)") from None
    rows = [f for f in found
            if (tag is None or f["tag"] == tag) and (taxonomy is None or f["taxonomy"] == taxonomy)]
    if not rows and (tag is not None or taxonomy is not None):
        asked = " ".join(([f"with the tag {tag!r}"] if tag is not None else []) +
                         ([f"in the taxonomy {taxonomy!r}"] if taxonomy is not None else []))
        raise ValueError(f"no fact of {company.ticker} {asked}")
    if quote is not None:
        rows = await _in_quote(rows, quote)
    return [FilingNumber(ticker=company.ticker, cik=cik, **f) for f in rows]
