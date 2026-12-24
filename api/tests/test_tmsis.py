"""The T-MSIS layout and the choices of codes that don't need a database (#50).

What a whole file looks like, written from coverage granted through the API, is in
tests/test_tmsis_eligible.py.
"""

import uuid
from datetime import date
from typing import Any
from unittest.mock import MagicMock

import pytest
from psycopg.types.range import Range

from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.determinations import Determination, EligibilitySegment
from app.models.person import PersonIdentifier
from app.models.status import ImmigrationStatus, ImmigrationStatusFact
from app.rules import Program
from app.tmsis.coding import REASONS, Coded, Coding, LeftOutError, nodes, passed, value
from app.tmsis.eligible import (
    EligibleFile,
    EligibleRun,
    _determinants,
    _immigration_code,
    _ssn_flag,
)
from app.tmsis.layout import FOREVER, LayoutError, _element, layout, source
from app.tmsis.spans import Span, joined

NOVEMBER = date(2026, 11, 1)
DECEMBER = date(2026, 12, 1)


def test_the_layout_is_cms_data_guide_for_every_segment_written() -> None:
    url, version, read = source()
    assert url.startswith("https://www.medicaid.gov/tmsis/dataguide/v4/")
    assert version == "4.0.42" and date.fromisoformat(read) >= date(2026, 12, 23)
    segments = layout()
    # Every segment of the Eligible file: 00019 is not one CMS defines.
    assert set(segments) == {f"ELG{n:05d}" for n in range(1, 23) if n != 19}
    for record_id, segment in segments.items():
        assert segment.length == 1000
        assert segment.elements[0].name == "RECORD-ID"
        taken: set[int] = set()
        for e in segment.elements:
            span = set(range(e.start, e.stop + 1))
            assert len(span) == e.size and not span & taken, (record_id, e.name)
            taken |= span
        assert max(taken) <= 1000


def test_a_record_puts_each_value_where_cms_reads_it() -> None:
    header = layout()["ELG00001"]
    line = header.record(
        {"FILE-NAME": "ELIGIBLE", "TOT-REC-CNT": 42, "DATE-FILE-CREATED": DECEMBER}, DECEMBER
    )
    assert len(line) == 1000
    assert line[:8] == "ELG00001"
    assert line[31:39] == "ELIGIBLE"  # FILE-NAME, positions 32 to 39
    assert line[67:78] == "00000000042"  # TOT-REC-CNT, 9(11), zero-filled from the left
    assert line[41:49] == "20261201"  # DATE-FILE-CREATED, CCYYMMDD
    assert line[49:57] == " " * 8  # START-OF-TIME-PERIOD, not given: blank
    assert line.rstrip() == line[: line.rstrip().__len__()]


@pytest.mark.parametrize(
    ("element", "given", "message"),
    [
        ("FILE-NAME", "ELIGIBLE|", "no pipe or asterisk"),
        ("STATE-NOTATION", "a*b", "no pipe or asterisk"),
        ("FILE-NAME", "ELIGIBLEX", "at most 8 characters"),
        ("TOT-REC-CNT", "12a", "digits only"),
        ("TOT-REC-CNT", 123456789012, "at most 11 characters"),
        ("FILE-STATUS-INDICATOR", "X", "not a valid value"),
    ],
)
def test_a_value_that_doesnt_fit_is_refused_not_sent(
    element: str, given: Any, message: str
) -> None:
    with pytest.raises(LayoutError, match=message):
        layout()["ELG00001"].record({element: given}, DECEMBER)


def test_a_value_is_valid_only_on_the_days_cms_lists_it_for() -> None:
    status = layout()["ELG00003"].element("IMMIGRATION-STATUS")
    assert status.allows("1", date(2026, 9, 30)) and not status.allows("1", date(2026, 10, 1))
    assert status.allows("4", date(2026, 10, 1)) and not status.allows("4", date(2026, 9, 30))
    assert status.field("4", DECEMBER) == "4"
    with pytest.raises(LayoutError, match="not a valid value on 2026-12-01"):
        status.field("1", DECEMBER)


def test_an_element_that_isnt_in_the_segment_is_refused() -> None:
    with pytest.raises(LayoutError, match="no element"):
        layout()["ELG00005"].record({"SSN": "900123456"}, DECEMBER)
    with pytest.raises(LayoutError, match="has no element WHATEVER"):
        layout()["ELG00005"].element("WHATEVER")


# -- which records a stretch gets -------------------------------------------------------


def _coded(group: str, program: Program = Program.NON_MAGI_MEDICAID, **more: Any) -> Coded:
    segment = EligibilitySegment(
        person_id=uuid.uuid4(),
        program=program,
        eligibility_group=group,
        period=Range(NOVEMBER, None, bounds="[)"),
    )
    defaults: dict[str, Any] = {
        "state_group": group.upper()[:6],
        "restricted": "1",
        "chip": "1",
        "income_standard": "02",
        "household_size": 1,
    }
    return Coded(segment, uuid.uuid4(), group, **(defaults | more))


QMB = _coded("23", Program.MSP, restricted="3", msp="qmb")
SLMB = _coded("25", Program.MSP, restricted="3", msp="slmb")
QI = _coded("26", Program.MSP, restricted="3", msp="qi")
EAD = _coded("46")
ADULT = _coded("72", Program.MAGI_MEDICAID, restricted="7", income_standard="01")


def _codes(rows: list[tuple[Coded, str, str, str]]) -> list[tuple[str, str, str, str]]:
    return [(c.group, dual, restricted, primary) for c, dual, restricted, primary in rows]


def test_a_partial_dual_has_restricted_benefits_in_the_msp_group() -> None:
    assert _codes(_determinants([QMB], medicare=True)) == [("23", "01", "3", "1")]
    assert _codes(_determinants([QI], medicare=True)) == [("26", "06", "3", "1")]


def test_a_qmb_or_slmb_with_full_medicaid_is_plus_and_primary_in_the_msp_group() -> None:
    assert _codes(_determinants([EAD, QMB], medicare=True)) == [
        ("23", "02", "1", "1"),
        ("46", "00", "1", "0"),
    ]
    assert _codes(_determinants([EAD, SLMB], medicare=True))[0] == ("25", "04", "1", "1")


def test_what_the_law_doesnt_allow_together_is_left_out() -> None:
    with pytest.raises(LeftOutError) as qi:
        _determinants([EAD, QI], medicare=True)
    assert qi.value.reason == "msp_with_full_medicaid"
    with pytest.raises(LeftOutError) as adult:
        _determinants([ADULT], medicare=True)
    assert adult.value.reason == "adult_group_with_medicare"


def test_full_medicaid_is_a_full_dual_with_medicare_and_the_first_group_is_primary() -> None:
    assert _codes(_determinants([EAD], medicare=True)) == [("46", "08", "1", "1")]
    assert _codes(_determinants([EAD, ADULT], medicare=False)) == [
        ("46", "00", "1", "1"),
        ("72", "00", "7", "0"),
    ]


def test_the_same_group_on_the_same_case_twice_is_one_record() -> None:
    twice = Coded(_coded("46").segment, EAD.case_id, "46", "46", "1", "1", "02", 1)
    assert _codes(_determinants([EAD, twice], medicare=False)) == [("46", "00", "1", "1")]


def test_stretches_with_the_same_values_one_after_the_other_are_joined() -> None:
    same = (("A", "1"),)
    spans = [
        Span(DECEMBER, date(2027, 1, 1), same),
        Span(NOVEMBER, DECEMBER, same),
        Span(date(2027, 1, 1), None, (("A", "2"),)),
        Span(date(2027, 3, 1), None, same),  # not right after: kept apart
    ]
    assert joined(spans) == [
        Span(NOVEMBER, date(2027, 1, 1), same),
        Span(date(2027, 1, 1), None, (("A", "2"),)),
        Span(date(2027, 3, 1), None, same),
    ]
    assert date(9999, 12, 31) == FOREVER


# -- numbers and status ------------------------------------------------------------------


def _number(status: VerificationStatus, source: EvidenceSource) -> PersonIdentifier:
    return PersonIdentifier(verification_status=status, source=source)


def test_an_ssn_is_verified_only_by_ssa() -> None:
    assert _ssn_flag(None) == "0"
    assert _ssn_flag(_number(VerificationStatus.VERIFIED, EvidenceSource.FDSH_SSA)) == "1"
    assert _ssn_flag(_number(VerificationStatus.VERIFIED, EvidenceSource.SSA_SVES)) == "1"
    assert _ssn_flag(_number(VerificationStatus.VERIFIED, EvidenceSource.DOCUMENT)) == "0"
    assert _ssn_flag(_number(VerificationStatus.PENDING, EvidenceSource.FDSH_SSA)) == "2"
    assert _ssn_flag(_number(VerificationStatus.UNVERIFIED, EvidenceSource.SELF_ATTESTED)) == "0"


def _status(status: ImmigrationStatus) -> ImmigrationStatusFact:
    return ImmigrationStatusFact(status=status)


def test_a_qualified_alien_until_october_2026_and_an_eligible_noncitizen_after() -> None:
    child = _coded("07", Program.MAGI_MEDICAID)
    lpr = _status(ImmigrationStatus.LAWFUL_PERMANENT_RESIDENT)
    assert _immigration_code(lpr, EAD, date(2026, 9, 30)) == "1"
    assert _immigration_code(lpr, EAD, date(2026, 10, 31)) == "4"
    refugee = _status(ImmigrationStatus.REFUGEE)
    assert _immigration_code(refugee, EAD, date(2026, 9, 30)) == "1"
    # A refugee is no longer eligible from October 2026: a child is still lawfully residing.
    assert _immigration_code(refugee, child, date(2026, 10, 31)) == "2"
    with pytest.raises(LeftOutError) as adult:
        _immigration_code(refugee, EAD, date(2026, 10, 31))
    assert adult.value.reason == "status_not_reportable"


# -- what a decision's trace says ---------------------------------------------------------


def _step(label: str, outcome: str, names: list[str], *children: dict[str, Any]) -> dict[str, Any]:
    inputs = [{"name": n, "value": f"{n}-value"} for n in names]
    return {"label": label, "outcome": outcome, "inputs": inputs, "children": list(children)}


def test_a_trace_is_read_by_the_last_step_that_tested_a_value() -> None:
    trace = _step(
        "top",
        "pass",
        ["special_income_limit", "spend_down"],
        _step("special", "fail", ["special_income_limit"]),
        _step("needy", "pass", ["spend_down"]),
    )
    assert [n["label"] for n in nodes(trace)] == ["top", "special", "needy"]
    assert value(trace, "spend_down") == "spend_down-value"
    assert value(trace, "nothing") is None
    assert passed(trace, "spend_down") and not passed(trace, "special_income_limit")


def _row(trace: dict[str, Any], **snapshot: Any) -> Determination:
    return Determination(fti=False, public_trace=trace, public_input=snapshot)


def test_long_term_care_through_the_magi_adult_group_is_left_to_its_magi_segment() -> None:
    trace = _step(
        "LTSS",
        "pass",
        [],
        _step(
            "Income and resources by the SSI method",
            "fail",
            [],
            _step("x", "fail", ["special_income_limit"]),
        ),
        _step("Eligible for the MAGI adult group", "pass", ["magi_adult_group"]),
    )
    row = _row(trace, level_of_care="highest", setting="nursing_facility")
    with pytest.raises(LeftOutError) as out:
        Coding(MagicMock()).coded(_coded("ltss").segment, row, uuid.uuid4())
    assert out.value.reason == "covered_by_magi"


def test_federal_tax_information_and_a_missing_household_size_are_left_out() -> None:
    fti = Determination(fti=True)
    fti.fti_part = None
    with pytest.raises(LeftOutError) as taxes:
        Coding(MagicMock()).coded(_coded("ead").segment, fti, uuid.uuid4())
    assert taxes.value.reason == "federal_tax_information"
    with pytest.raises(LeftOutError) as size:
        Coding(MagicMock()).coded(
            _coded("ead").segment, _row(_step("EAD", "pass", [])), uuid.uuid4()
        )
    assert size.value.reason == "household_size_unknown"


def test_every_reason_is_counted_by_name_and_nothing_else() -> None:
    with pytest.raises(AssertionError):
        LeftOutError("because")
    assert all(text and len(code) <= 30 for code, text in REASONS.items())


def test_a_segment_no_case_links_is_left_out() -> None:
    session = MagicMock()
    session.get.return_value = Determination(application_id=None)
    run = EligibleRun(NOVEMBER)
    assert EligibleFile(session)._coded(uuid.uuid4(), [EAD.segment], run) == []
    assert run.left_out == {"no_case": 1}


def test_a_child_the_funding_rule_places_elsewhere_is_left_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("MagiApplicationFacts", "coverage_facts", "FundingFacts", "parameter_set"):
        monkeypatch.setattr(f"app.tmsis.coding.{name}", MagicMock())
    found = MagicMock()
    found.find.return_value.value = "pregnant"
    monkeypatch.setattr(
        "app.tmsis.coding.Evaluator",
        MagicMock(return_value=MagicMock(evaluate=MagicMock(return_value=found))),
    )
    child = _coded("child", Program.MAGI_MEDICAID).segment
    row = Determination(fti=False, public_input={}, dates={"benefit_month": "2026-11-01"})
    with pytest.raises(LeftOutError) as out:
        Coding(MagicMock())._funding(row, child)
    assert out.value.reason == "funding_undecided"


def test_an_element_without_a_fixed_length_place_is_refused() -> None:
    raw = {
        "number": "ELG999",
        "name": "X",
        "size": "X(2)",
        "start": None,
        "stop": None,
        "values": [],
    }
    with pytest.raises(LayoutError, match="ELG999: no fixed-length"):
        _element(raw)
