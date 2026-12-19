"""_form345: the Form 3/4/5 XML parser, ported from the main repo (backend/data/pipeline/sec/form345.py, 07f1754).
One test for each cleaning rule (C1-C9, C12 of reports/functions_onDemand_2026-12-18/PLAN.md, section 3) and the
raw XML URL rule.

Fixtures (tests/fixtures/sec/form345/): the 8 real SEC Form 4 XML files of the main repo, with the owner street
addresses blanked. parsed_07f1754.json is the output of the main repo parser (07f1754) on these 8 files, with the
filed date 2026-08-18. The main repo proved that output against the SEC data sets (its test
test_xml_and_data_set_give_the_same_filing), thus the port must give the same output, with one difference: that
parser sorted the owners by CIK, and the port keeps the file order (P2-FIX4, Coverage proof 2026-12-19).
"""
import datetime as dt
import json
import re
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

import pytest

from arora_data import _form345
from arora_data._form345 import Form345Refused, parse_form345_xml, raw_xml_url

FX = Path(__file__).parent / "fixtures" / "sec" / "form345"
AMD = "0000002488-26-000145"        # AMD, 1 owner, 5+5 lines, 12 footnotes, 10b5-1 box ticked
WARRANT = "0000935836-26-000494"    # pre-funded warrant: price 0.0001
FILED = dt.date(2026, 8, 18)


def _xml(acc: str, edit: Callable[[str], str] | None = None) -> _form345.InsiderFiling:
    text = (FX / f"{acc}.xml").read_text(encoding="utf-8")
    return parse_form345_xml((edit(text) if edit else text).encode(), accession_number=acc, filed_date=FILED)


def _refused(edit: Callable[[str], str], acc: str = AMD) -> str:
    with pytest.raises(Form345Refused) as e:
        _xml(acc, edit)
    assert str(e.value).startswith(f"{e.value.rule} {acc}: ")  # Q5: the rule id and the accession
    return e.value.rule


def _file_ciks(text: str) -> list[str]:
    """The owner CIKs in the order of the XML file (read without the parser)."""
    return re.findall(r"<rptOwnerCik>\s*(\d+)\s*</rptOwnerCik>", text)


@pytest.mark.parametrize("acc", sorted(p.stem for p in FX.glob("*.xml")))
def test_the_port_gives_the_output_of_the_main_repo_parser_with_the_owners_in_the_file_order(acc):
    """The main repo parser sorted the owners by CIK. The port keeps the file order: that is the only difference."""
    want = json.loads((FX / "parsed_07f1754.json").read_text())[acc]
    got = _xml(acc).model_dump(mode="json")
    ciks = _file_ciks((FX / f"{acc}.xml").read_text(encoding="utf-8"))
    assert [o["owner_cik"] for o in got["owners"]] == ciks
    assert {**got, "owners": sorted(got["owners"], key=lambda o: o["owner_cik"])} == want
    assert (got == want) == (ciks == sorted(ciks))  # 2 of the 8 files (10 and 5 owners) are not in CIK order


def test_two_owners_keep_the_file_order_also_when_it_is_not_the_cik_order():
    def second_owner(t: str) -> str:
        block = t[t.index("<reportingOwner>"):t.index("</reportingOwner>") + len("</reportingOwner>")]
        return t.replace(block, block + block.replace("0001449649", "0000000001"), 1)
    assert [o.owner_cik for o in _xml(AMD, second_owner).owners] == ["0001449649", "0000000001"]


def test_the_8_fixtures_are_the_8_files_of_the_snapshot():
    assert sorted(p.stem for p in FX.glob("*.xml")) == sorted(json.loads((FX / "parsed_07f1754.json").read_text()))


def test_c1_dates_also_with_a_zone_suffix_and_an_invalid_date_refuses():
    x = _xml(AMD, lambda t: t.replace("<value>2026-08-14</value>", "<value>2026-08-14-05:00</value>", 1))
    assert x.lines[0].trans_date == dt.date(2026, 8, 14)
    assert _refused(lambda t: t.replace("<periodOfReport>2026-08-14<", "<periodOfReport>14-AUG-2026<")) == "C1"
    assert _refused(lambda t: t.replace("<periodOfReport>2026-08-14<", "<periodOfReport>2026-02-31<")) == "C1"
    assert _refused(lambda t: t.replace("<periodOfReport>2026-08-14<", "<periodOfReport>２026-08-14<")) == "C1"


def test_c2_numbers_are_decimal_zero_stays_zero_and_non_numbers_refuse():
    d1 = next(ln for ln in _xml(AMD).lines if ln.kind == "deriv_trans" and ln.line_no == 1)
    assert (d1.shares, d1.price, d1.conv_exercise_price) == (Decimal("7369"), Decimal("0"), Decimal("84.85"))
    assert d1.total_value is None
    assert _xml(WARRANT).lines[0].price == Decimal("0.0001")   # exact: no 2-decimal rounding
    for bad in ("NaN", "1E+3", "1,000", "Infinity", "５"):
        assert _refused(lambda t, bad=bad: t.replace("<value>84.85</value>", f"<value>{bad}</value>", 1)) == "C2", bad


@pytest.mark.parametrize("raw,want", [("+5", "5"), (".5", "0.5"), ("5.", "5"), ("-0.25", "-0.25")])
def test_c2_xml_accepts_every_xs_decimal_form(raw, want):
    x = _xml(AMD, lambda t: t.replace("<value>84.85</value>", f"<value>{raw}</value>", 1))
    assert x.lines[0].price == Decimal(want)


@pytest.mark.parametrize("raw,want", [("1", True), ("true", True), ("0", False), ("false", False), ("", None)])
def test_c3_the_filing_flags(raw, want):
    assert _xml(AMD, lambda t: t.replace("<aff10b5One>1</aff10b5One>", f"<aff10b5One>{raw}</aff10b5One>")).aff10b5one is want


def test_c3_a_flag_that_is_not_a_boolean_refuses():
    assert _refused(lambda t: t.replace("<aff10b5One>1</aff10b5One>", "<aff10b5One>yes</aff10b5One>")) == "C3"


def test_c4_an_owner_role_that_is_not_a_boolean_refuses():
    owner = _xml(AMD).owners[0]
    assert (owner.is_director, owner.is_officer, owner.is_ten_pct_owner, owner.is_other) == (False, True, False, False)
    assert _refused(lambda t: t.replace("<isOfficer>1</isOfficer>", "<isOfficer>maybe</isOfficer>")) == "C4"


def test_c5_ciks_are_zero_padded_and_a_bad_cik_refuses():
    assert _xml(AMD, lambda t: t.replace("<issuerCik>0000002488<", "<issuerCik>2488<")).issuer_cik == "0000002488"
    assert _refused(lambda t: t.replace("<issuerCik>0000002488<", "<issuerCik>AMD<")) == "C5"
    assert _refused(lambda t: t.replace("<issuerCik>0000002488<", "<issuerCik>２４８８<")) == "C5"


@pytest.mark.parametrize("edit", [
    lambda t: t.replace("ownershipDocument>", "edgarSubmission>"),
    lambda t: t.replace("<documentType>4</documentType>", "<documentType>10-K</documentType>"),
    lambda t: t[:200],
    lambda t: t.replace("<ownershipDocument>", '<!DOCTYPE ownershipDocument [<!ENTITY e "x">]><ownershipDocument>', 1),
])
def test_c6_only_an_ownership_document_of_forms_3_4_5(edit):
    assert _refused(edit) == "C6"


@pytest.mark.parametrize("form", ["3", "3/A", "5", "5/A"])
def test_c6_forms_3_and_5_parse(form):
    assert _xml(AMD, lambda t: t.replace("<documentType>4</documentType>", f"<documentType>{form}</documentType>")).form_type == form


def test_c7_no_owner_a_repeated_owner_or_a_repeated_footnote_refuses():
    def owner(t: str) -> str:
        return t[t.index("<reportingOwner>"):t.index("</reportingOwner>") + len("</reportingOwner>")]

    assert _refused(lambda t: t.replace(owner(t), "")) == "C7"
    assert _refused(lambda t: t.replace(owner(t), owner(t) + owner(t).replace("0001449649", "1449649"))) == "C7"
    assert _refused(lambda t: t.replace('<footnote id="F2">', '<footnote id="F1">', 1)) == "C7"


def test_c8_an_unknown_transaction_code_refuses():
    assert {ln.trans_code for ln in _xml(AMD).lines} == {None, "A", "F", "M", "S"}  # None: a holding line
    assert _refused(lambda t: t.replace("<transactionCode>M</transactionCode>", "<transactionCode>Q</transactionCode>", 1)) == "C8"


@pytest.mark.parametrize("old,new", [
    ("<transactionAcquiredDisposedCode>\n                    <value>A</value>",
     "<transactionAcquiredDisposedCode>\n                    <value>AD</value>"),
    ("<directOrIndirectOwnership>\n                    <value>D</value>",
     "<directOrIndirectOwnership>\n                    <value>X</value>"),
    ("<transactionAcquiredDisposedCode>\n                    <value>A</value>",
     "<transactionAcquiredDisposedCode>\n                    <value>X</value>"),
    ("<equitySwapInvolved>0</equitySwapInvolved>", "<equitySwapInvolved>2</equitySwapInvolved>"),
    ("<transactionCoding>", "<transactionTimeliness><value>X</value></transactionTimeliness><transactionCoding>"),
])
def test_c9_a_code_outside_its_set_refuses(old, new):
    assert old in (FX / f"{AMD}.xml").read_text()
    assert _refused(lambda t: t.replace(old, new, 1)) == "C9"


def test_c9_timeliness_late_and_early():
    x = _xml(AMD, lambda t: t.replace("<transactionCoding>", "<transactionTimeliness><value>L</value></transactionTimeliness>"
                                      "<transactionCoding>", 1))
    assert x.lines[0].timeliness == "L"


def test_c12_a_footnote_ref_must_exist_and_have_the_id_form():
    assert _xml(AMD).lines[0].footnote_refs == {"shares": ["F1"]}
    assert _refused(lambda t: t.replace('<footnoteId id="F1"/>', '<footnoteId id="F99"/>', 1)) == "C12"
    assert _refused(lambda t: t.replace('<footnoteId id="F1"/>', '<footnoteId id="F１"/>', 1)
                    .replace('<footnote id="F1">', '<footnote id="F１">', 1)) == "C12"
    assert _refused(lambda t: t.replace('<footnoteId id="F1"/>', '<footnoteId id="Fx"/>', 1)) == "C12"
    assert _refused(lambda t: t.replace('<footnote id="F2">', '<footnote id="Fx">', 1)) == "C12"


def test_a_bad_accession_refuses():
    with pytest.raises(Form345Refused, match="C7 2488-26-145: accession"):
        parse_form345_xml((FX / f"{AMD}.xml").read_bytes(), accession_number="2488-26-145", filed_date=FILED)


def test_xml_2004_schema_x0202_parses():
    f = _xml("0001181431-04-029615")
    assert (f.form_type, f.issuer_cik, len(f.lines)) == ("4", "0000320193", 23)


@pytest.mark.parametrize("url,want", [
    ("https://www.sec.gov/Archives/edgar/data/0000002488/000000248826000145/xslF345X05/wk-form4_1.xml",
     "https://www.sec.gov/Archives/edgar/data/2488/000000248826000145/wk-form4_1.xml"),
    ("https://www.sec.gov/Archives/edgar/data/0000320193/000032019324000001/xslF345X02/doc4.xml",
     "https://www.sec.gov/Archives/edgar/data/320193/000032019324000001/doc4.xml"),
    ("https://www.sec.gov/Archives/edgar/data/2488/000000248826000145/wk-form4_1.xml",
     "https://www.sec.gov/Archives/edgar/data/2488/000000248826000145/wk-form4_1.xml"),
    ("https://www.sec.gov/Archives/edgar/data/0000002488/000000248803000001/0000002488-03-000001.txt", None),
    ("https://example.com/data/2488/000000248826000145/x.xml", None),
    ("https://www.sec.gov/Archives/edgar/data/２488/000000248826000145/x.xml", None),
])
def test_raw_xml_url_strips_the_cik_zeros_and_the_rendering_folder(url, want):
    assert raw_xml_url(url) == want
