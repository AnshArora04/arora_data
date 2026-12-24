"""The XML of one SEC Form 3, 4 or 5 (an ownershipDocument): the parser of usa_insider_trades().

Ported from the main repo, backend/data/pipeline/sec/form345.py at 07f1754 (the XML part only; the data-set part
and its rules C10, C11, C13 and C14 do not apply, because nothing is loaded). The rules and the row shapes are the
same. Changes: the errors are ValueError (Form345Refused) with the rule id and the accession (Q5), and the models
have no line_source and no source.

``parse_form345_xml(bytes, accession_number=, filed_date=)`` reads one ownershipDocument. The XML holds neither the
accession nor the filed date, thus the caller gives both. ``raw_xml_url(url)`` gives the raw XML URL of a Form 3/4/5
filing URL. Rules C1-C9 and C12: reports/functions_onDemand_2026-12-18/PLAN.md, section 3.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any, Literal, NamedTuple, cast

import defusedxml.ElementTree as DET
from defusedxml import DefusedXmlException
from pydantic import BaseModel, Field

FORMS = frozenset({"3", "3/A", "4", "4/A", "5", "5/A"})
TRANS_CODES = frozenset("PSVADFIMCEHOXGLWZJKU")
_ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}", re.ASCII)
_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.(\d*))?|\.(\d+))", re.ASCII)  # xs:decimal
_XML_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:Z|[+-]\d{2}:\d{2})?", re.ASCII)
_FOOTNOTE_ID = re.compile(r"F\d+", re.ASCII)
_CIK = re.compile(r"\d{1,10}", re.ASCII)

InsiderForm = Literal["3", "3/A", "4", "4/A", "5", "5/A"]
LineKind = Literal["nonderiv_trans", "nonderiv_holding", "deriv_trans", "deriv_holding"]


class InsiderOwner(BaseModel):
    owner_cik: str
    owner_name: str | None = None
    is_director: bool
    is_officer: bool
    is_ten_pct_owner: bool
    is_other: bool
    officer_title: str | None = None
    other_text: str | None = None


class InsiderLine(BaseModel):
    """One line of Table I (nonderiv_*) or Table II (deriv_*); line_no is 1-based in filing order."""

    kind: LineKind
    line_no: int
    security_title: str | None = None
    trans_date: date | None = None
    deemed_execution_date: date | None = None
    trans_form_type: str | None = None
    trans_code: str | None = None
    equity_swap: bool | None = None
    timeliness: str | None = None
    shares: Decimal | None = None
    price: Decimal | None = None
    total_value: Decimal | None = None
    acquired_disposed: str | None = None
    conv_exercise_price: Decimal | None = None
    exercise_date: date | None = None
    expiration_date: date | None = None
    underlying_title: str | None = None
    underlying_shares: Decimal | None = None
    underlying_value: Decimal | None = None
    shares_after: Decimal | None = None
    value_after: Decimal | None = None
    direct_indirect: str | None = None
    nature_of_ownership: str | None = None
    # field name -> footnote ids, e.g. {"price": ["F1"], "coding": ["F2"]}
    footnote_refs: dict[str, list[str]] = Field(default_factory=dict)


class InsiderFootnote(BaseModel):
    footnote_id: str
    text: str


class InsiderFiling(BaseModel):
    accession_number: str
    issuer_cik: str
    form_type: InsiderForm
    filed_date: date
    period_of_report: date | None = None
    date_of_orig_sub: date | None = None
    aff10b5one: bool | None = None
    not_subject_sec16: bool | None = None
    no_securities_owned: bool | None = None
    issuer_name: str | None = None
    issuer_symbol: str | None = None
    remarks: str | None = None
    owners: list[InsiderOwner]  # in the filing order (the main repo parser sorted them by CIK)
    lines: list[InsiderLine] = Field(default_factory=list)
    footnotes: list[InsiderFootnote] = Field(default_factory=list)


class Form345Refused(ValueError):
    def __init__(self, rule: str, detail: str, accession_number: str = "") -> None:
        self.rule = rule
        self.detail = detail
        super().__init__(f"{rule} {accession_number}: {detail}" if accession_number else f"{rule}: {detail}")


# ---- cleaning rules (one helper for each rule; each raises Form345Refused with its id) ----

# Runs of whitespace become 1 space.
def _text(v: str | None) -> str | None:
    return " ".join((v or "").split()) or None


def _date(v: str | None) -> date | None:
    """C1: YYYY-MM-DD with an optional zone suffix."""
    s = (v or "").strip()
    if not s:
        return None
    try:
        if m := _XML_DATE.fullmatch(s):
            return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        pass
    raise Form345Refused("C1", f"invalid date {s!r}")


def _num(v: str | None) -> Decimal | None:
    """C2: a plain decimal or empty (never NaN, Infinity or an exponent); 0 stays 0."""
    s = (v or "").strip()
    if not s:
        return None
    if _NUMBER.fullmatch(s) is None:
        raise Form345Refused("C2", f"not a number {s!r}")
    return Decimal(s)


def _bool(v: str | None, rule: str) -> bool | None:
    """C3 (filing flags, aff10b5One), C4 (owner roles) and C9 (equity swap): 1/true, 0/false, '' = None."""
    s = (v or "").strip().lower()
    if s in ("1", "true"):
        return True
    if s in ("0", "false"):
        return False
    if not s:
        return None
    raise Form345Refused(rule, f"not a boolean {v!r}")


def _cik(v: str | None) -> str:
    """C5: a CIK of 1-10 digits, zero-padded to 10."""
    s = (v or "").strip()
    if not _CIK.fullmatch(s):
        raise Form345Refused("C5", f"invalid CIK {v!r}")
    return s.zfill(10)


def _form(v: str | None) -> InsiderForm:
    """C6: the document type is a Form 3, 4 or 5, or its /A."""
    s = (v or "").strip()
    if s not in FORMS:
        raise Form345Refused("C6", f"document type {v!r}")
    return cast(InsiderForm, s)


def _code(v: str | None) -> str | None:
    """C8: an SEC transaction code, or '' = None."""
    s = (v or "").strip()
    if not s:
        return None
    if s not in TRANS_CODES:
        raise Form345Refused("C8", f"transaction code {v!r}")
    return s


def _one_of(allowed: str) -> Callable[[str | None], str | None]:
    """C9: a 1-letter code from ``allowed`` (A/D, D/I, E/L), or '' = None."""
    codes = frozenset(allowed)   # a set, not the string: "AD" in "AD" is a substring match
    def check(v: str | None) -> str | None:
        s = (v or "").strip()
        if not s:
            return None
        if s not in codes:
            raise Form345Refused("C9", f"code {v!r} not in {allowed}")
        return s
    return check


# Footnote ids in number order (F2 before F10): the order carries no meaning.
def _by_number(ids: list[str]) -> list[str]:
    return sorted(ids, key=lambda i: int(i[1:]))


def _notes(notes: list[InsiderFootnote]) -> list[InsiderFootnote]:
    for n in notes:
        if not _FOOTNOTE_ID.fullmatch(n.footnote_id):
            raise Form345Refused("C12", f"footnote id {n.footnote_id!r}")
    return sorted(notes, key=lambda n: int(n.footnote_id[1:]))


def _check_refs(lines: list[InsiderLine], footnotes: list[InsiderFootnote]) -> None:
    """C12: each footnote id on a line exists in the filing's footnotes."""
    known = {f.footnote_id for f in footnotes}
    for line in lines:
        for key, ids in line.footnote_refs.items():
            if missing := [i for i in ids if i not in known]:
                raise Form345Refused("C12", f"{line.kind} {line.line_no} {key}: no footnote {missing}")


# ---- the line fields ----

_TRANS = ("nonderiv_trans", "deriv_trans")
_DERIV = ("deriv_trans", "deriv_holding")
_ALL = ("nonderiv_trans", "nonderiv_holding", "deriv_trans", "deriv_holding")


class _Field(NamedTuple):
    name: str
    kinds: tuple[str, ...]
    xml: str            # path under the line element; 'transactionCoding/x' = no <value>
    conv: Callable[[str | None], Any]


_FIELDS: tuple[_Field, ...] = (
    _Field("security_title", _ALL, "securityTitle", _text),
    _Field("conv_exercise_price", _DERIV, "conversionOrExercisePrice", _num),
    _Field("trans_date", _TRANS, "transactionDate", _date),
    _Field("deemed_execution_date", _TRANS, "deemedExecutionDate", _date),
    _Field("trans_form_type", _ALL, "transactionCoding/transactionFormType", _text),
    _Field("trans_code", _TRANS, "transactionCoding/transactionCode", _code),
    _Field("equity_swap", _TRANS, "transactionCoding/equitySwapInvolved", lambda v: _bool(v, "C9")),
    _Field("timeliness", _TRANS, "transactionTimeliness", _one_of("EL")),
    _Field("shares", _TRANS, "transactionAmounts/transactionShares", _num),
    _Field("total_value", ("deriv_trans",), "transactionAmounts/transactionTotalValue", _num),
    _Field("price", _TRANS, "transactionAmounts/transactionPricePerShare", _num),
    _Field("acquired_disposed", _TRANS, "transactionAmounts/transactionAcquiredDisposedCode", _one_of("AD")),
    _Field("exercise_date", _DERIV, "exerciseDate", _date),
    _Field("expiration_date", _DERIV, "expirationDate", _date),
    _Field("underlying_title", _DERIV, "underlyingSecurity/underlyingSecurityTitle", _text),
    _Field("underlying_shares", _DERIV, "underlyingSecurity/underlyingSecurityShares", _num),
    _Field("underlying_value", _DERIV, "underlyingSecurity/underlyingSecurityValue", _num),
    _Field("shares_after", _ALL, "postTransactionAmounts/sharesOwnedFollowingTransaction", _num),
    _Field("value_after", _ALL, "postTransactionAmounts/valueOwnedFollowingTransaction", _num),
    _Field("direct_indirect", _ALL, "ownershipNature/directOrIndirectOwnership", _one_of("DI")),
    _Field("nature_of_ownership", _ALL, "ownershipNature/natureOfOwnership", _text),
)
# The footnotes of the coding block (form type, code, swap) are one key.
_CODING = "coding"
_CODING_FIELDS = frozenset({"trans_form_type", "trans_code", "equity_swap"})


# ---- XML ----

def _local(tag: Any) -> str:
    return str(tag).rsplit("}", 1)[-1]


def _find(el: Any, path: str) -> Any:
    for part in path.split("/"):
        if el is None:
            return None
        el = next((c for c in el if _local(c.tag) == part), None)
    return el


def _all(el: Any, name: str) -> list[Any]:
    return [c for c in el if _local(c.tag) == name] if el is not None else []


def _xml_text(el: Any, path: str) -> str | None:
    node = _find(el, path)
    return None if node is None else "".join(node.itertext()).strip()


def _ids(el: Any) -> list[str]:
    ids = [(c.get("id") or "").strip() for c in _all(el, "footnoteId")]
    for i in ids:
        if not _FOOTNOTE_ID.fullmatch(i):
            raise Form345Refused("C12", f"footnote id {i!r}")
    return _by_number(ids)


def _xml_line(kind: LineKind, line_no: int, el: Any) -> InsiderLine:
    values: dict[str, Any] = {}
    refs: dict[str, list[str]] = {}
    for f in _FIELDS:
        if kind not in f.kinds:
            continue
        if f.name in _CODING_FIELDS:
            values[f.name] = f.conv(_xml_text(el, f.xml))
            continue
        node = _find(el, f.xml)
        values[f.name] = f.conv(_xml_text(node, "value"))
        if ids := _ids(node):
            refs[f.name] = ids
    if ids := _ids(_find(el, "transactionCoding")):
        refs[_CODING] = ids
    return InsiderLine(kind=kind, line_no=line_no, footnote_refs=refs, **values)


def _xml_owner(el: Any) -> InsiderOwner:
    rel = _find(el, "reportingOwnerRelationship")

    def role(name: str) -> bool:
        v = _xml_text(rel, name)
        try:
            return bool(_bool(v, "C4"))
        except Form345Refused:
            raise Form345Refused("C4", f"{name} {v!r}") from None

    return InsiderOwner(
        owner_cik=_cik(_xml_text(el, "reportingOwnerId/rptOwnerCik")),
        owner_name=_text(_xml_text(el, "reportingOwnerId/rptOwnerName")),
        is_director=role("isDirector"), is_officer=role("isOfficer"),
        is_ten_pct_owner=role("isTenPercentOwner"), is_other=role("isOther"),
        officer_title=_text(_xml_text(rel, "officerTitle")), other_text=_text(_xml_text(rel, "otherText")))


_XML_TABLES: tuple[tuple[str, str, LineKind], ...] = (("nonDerivativeTable", "nonDerivativeTransaction", "nonderiv_trans"),
               ("nonDerivativeTable", "nonDerivativeHolding", "nonderiv_holding"),
               ("derivativeTable", "derivativeTransaction", "deriv_trans"),
               ("derivativeTable", "derivativeHolding", "deriv_holding"))


def parse_form345_xml(data: bytes, *, accession_number: str, filed_date: date) -> InsiderFiling:
    """One Form 3/4/5 ownershipDocument (schema X0202 on) -> the exact filing. A rule that fails raises
    Form345Refused (a ValueError) with the rule id and the accession."""
    try:
        return _parse(data, accession_number, filed_date)
    except Form345Refused as e:
        raise Form345Refused(e.rule, e.detail, accession_number) from None


def _parse(data: bytes, accession_number: str, filed_date: date) -> InsiderFiling:
    if not _ACCESSION.fullmatch(accession_number):
        raise Form345Refused("C7", f"accession {accession_number!r}")
    try:
        root = DET.fromstring(data)
    except (DET.ParseError, DefusedXmlException) as e:  # DefusedXmlException: an entity or a DTD (refused)
        raise Form345Refused("C6", f"not XML: {e!r}") from e
    if _local(root.tag) != "ownershipDocument":
        raise Form345Refused("C6", f"root element {_local(root.tag)!r}")
    owners = [_xml_owner(o) for o in _all(root, "reportingOwner")]
    if not owners or len({o.owner_cik for o in owners}) != len(owners):
        raise Form345Refused("C7", "no reporting owner, or a repeated owner CIK")
    lines = [_xml_line(kind, no, el)
             for table, tag, kind in _XML_TABLES
             for no, el in enumerate(_all(_find(root, table), tag), 1)]
    notes = [InsiderFootnote(footnote_id=(n.get("id") or "").strip(), text=_text("".join(n.itertext())) or "")
             for n in _all(_find(root, "footnotes"), "footnote")]
    if len({n.footnote_id for n in notes}) != len(notes):
        raise Form345Refused("C7", "repeated footnote id")
    notes = _notes(notes)
    _check_refs(lines, notes)
    return InsiderFiling(
        accession_number=accession_number, issuer_cik=_cik(_xml_text(root, "issuer/issuerCik")),
        form_type=_form(_xml_text(root, "documentType")),
        filed_date=filed_date,
        period_of_report=_date(_xml_text(root, "periodOfReport")),
        date_of_orig_sub=_date(_xml_text(root, "dateOfOriginalSubmission")),
        aff10b5one=_bool(_xml_text(root, "aff10b5One"), "C3"),
        not_subject_sec16=_bool(_xml_text(root, "notSubjectToSection16"), "C3"),
        no_securities_owned=_bool(_xml_text(root, "noSecuritiesOwned"), "C3"),
        issuer_name=_text(_xml_text(root, "issuer/issuerName")),
        issuer_symbol=_text(_xml_text(root, "issuer/issuerTradingSymbol")),
        remarks=_text(_xml_text(root, "remarks")),
        owners=owners, lines=lines, footnotes=notes)


# ---- URL ----

_FILING_URL = re.compile(
    r"(https://www\.sec\.gov/Archives/edgar/data/)0*(\d+)/(\d{18})/(?:xslF345X\d+/)?([^/]+\.xml)", re.ASCII)


def raw_xml_url(filing_url: str) -> str | None:
    """A Form 3/4/5 filing URL -> the raw XML URL: the CIK without leading zeros (the zero-padded path answers HTTP
    301, T3) and without the ``xslF345X0n/`` rendering folder. None for a URL that is not an XML document (about 12k
    filings of 2003 are ``.txt``; rule I2)."""
    m = _FILING_URL.fullmatch(filing_url.strip())
    return f"{m[1]}{m[2]}/{m[3]}/{m[4]}" if m else None
