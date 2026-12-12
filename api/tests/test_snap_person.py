"""SNAP citizenship and immigration status, and the student rule (#33). Worked cases are in
api/golden/snap/immigration.yaml and student.yaml."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.golden import repository_parameters
from app.rules import EvaluationDates, Evaluator, Outcome
from app.rules.programs.snap.person import (
    SnapImmigrationFacts,
    SnapStatus,
    SnapStudentFacts,
    age_on,
    months_between,
    snap_immigration_status,
    snap_student,
)

PARAMS = repository_parameters()
DATES = EvaluationDates(benefit_month=date(2026, 11, 1))
RANK = {Outcome.PASS: 0, Outcome.UNKNOWN: 1, Outcome.FAIL: 2}


def _status(**kw: Any):  # type: ignore[no-untyped-def]
    facts = SnapImmigrationFacts.model_validate({"person": "ana", **kw})
    return Evaluator(PARAMS, DATES).evaluate(snap_immigration_status, facts)


def _student(**kw: Any):  # type: ignore[no-untyped-def]
    facts = SnapStudentFacts.model_validate(
        {"person": "sam", "enrolled_half_time": True, "age": 22, **kw}
    )
    return Evaluator(PARAMS, DATES).evaluate(snap_student, facts)


def _outcomes(trace: Any) -> dict[str, Outcome]:
    return {c.label: c.outcome for c in trace.walk()}


LPR = {
    "status": "lpr",
    "birth_date": "1980-01-01",
    "qualified_since": "2025-01-01",
    "work_quarters": 0,
}


def test_age_and_month_arithmetic() -> None:
    assert age_on(date(2000, 3, 15), date(2026, 3, 14)) == 25
    assert age_on(date(2000, 3, 15), date(2026, 3, 15)) == 26
    assert months_between(date(2021, 11, 1), date(2026, 11, 1)) == 60
    assert months_between(date(2021, 11, 2), date(2026, 11, 1)) == 59


@pytest.mark.parametrize(
    ("status", "outcome"),
    [
        ("national", Outcome.PASS),
        ("cofa", Outcome.PASS),
        ("asylee", Outcome.FAIL),
        ("parolee", Outcome.FAIL),
        ("other_lawful", Outcome.FAIL),
        ("undocumented", Outcome.FAIL),
    ],
)
def test_status_alone(status: str, outcome: Outcome) -> None:
    trace = _status(status=status)
    assert trace.outcome is outcome
    assert trace.reason_codes() == ([] if outcome is Outcome.PASS else ["SNAP-STATUS-INELIGIBLE"])
    # Conditions for permanent residents are not asked of anyone else.
    assert trace.find("work_quarters") is None


def test_every_status_has_a_treatment() -> None:
    for status in SnapStatus:
        assert _status(status=status.value).outcome in (Outcome.PASS, Outcome.FAIL, Outcome.UNKNOWN)


@pytest.mark.parametrize(
    ("extra", "label"),
    [
        (
            {"groups": ["hmong_or_highland_lao"]},
            "Was a refugee or similar before adjusting, or belongs to an exempt group",
        ),
        (
            {"earlier_statuses": ["iraqi_afghan_siv"]},
            "Was a refugee or similar before adjusting, or belongs to an exempt group",
        ),
        ({"disability_benefits": True}, "Receives disability benefits"),
        ({"military_connection": True}, "Military connection"),
    ],
)
def test_permanent_resident_conditions(extra: dict[str, Any], label: str) -> None:
    trace = _status(**{**LPR, **extra})
    assert trace.outcome is Outcome.PASS
    assert _outcomes(trace)[label] is Outcome.PASS


def test_permanent_resident_conditions_that_do_not_qualify() -> None:
    battered = _status(**{**LPR, "earlier_statuses": ["battered", "conditional_entrant"]})
    assert battered.outcome is Outcome.FAIL
    assert battered.reason_codes() == ["SNAP-LPR-NO-CONDITION"]
    # 65 or older in 1996 without lawful residence then, or residing then but younger.
    old = _status(**{**LPR, "birth_date": "1931-08-22"})
    assert old.outcome is Outcome.FAIL
    young = _status(
        **{**LPR, "birth_date": "1931-08-23", "lawfully_residing_on_august_22_1996": True}
    )
    assert young.outcome is Outcome.FAIL
    eighteen = _status(**{**LPR, "birth_date": "2008-11-01"})
    assert eighteen.outcome is Outcome.FAIL
    quarters = _status(**{**LPR, "work_quarters": 39})
    assert quarters.outcome is Outcome.FAIL


@settings(max_examples=50, deadline=None)
@given(
    quarters=st.integers(min_value=0, max_value=60),
    more=st.integers(min_value=0, max_value=20),
    since=st.dates(min_value=date(1990, 1, 1), max_value=date(2026, 11, 1)),
    earlier=st.integers(min_value=0, max_value=4000),
)
def test_more_history_never_hurts_a_permanent_resident(
    quarters: int, more: int, since: date, earlier: int
) -> None:
    def outcome(q: int, s: date) -> Outcome:
        return _status(**{**LPR, "work_quarters": q, "qualified_since": s.isoformat()}).outcome

    sooner = date.fromordinal(max(since.toordinal() - earlier, date(1990, 1, 1).toordinal()))
    assert RANK[outcome(quarters + more, sooner)] <= RANK[outcome(quarters, since)]


def test_student_exemptions_one_by_one() -> None:
    assert _student().outcome is Outcome.FAIL
    for flag, label in [
        ("unfit", "Physically or mentally unfit"),
        ("receives_tanf", "Receives RI Works"),
        ("work_study", "In work study"),
        ("on_the_job_training", "In on-the-job training"),
        ("training_program_placement", "Placed by an employment and training program"),
    ]:
        trace = _student(**{flag: True})
        assert trace.outcome is Outcome.PASS, flag
        assert _outcomes(trace)[label] is Outcome.PASS


@pytest.mark.parametrize(
    ("age", "outcome"),
    [
        (17, Outcome.PASS),
        (18, Outcome.FAIL),
        (49, Outcome.FAIL),
        (50, Outcome.PASS),
        (None, Outcome.UNKNOWN),
    ],
)
def test_student_ages(age: int | None, outcome: Outcome) -> None:
    assert _student(age=age).outcome is outcome


def test_student_work_and_dependents_edges() -> None:
    assert _student(weekly_work_hours="19.99").outcome is Outcome.FAIL
    assert (
        _student(weekly_work_hours=20, self_employed=True, weekly_earnings=145).outcome
        is Outcome.PASS
    )
    assert _student(dependent_ages=[6], adequate_child_care=False).outcome is Outcome.PASS
    assert _student(dependent_ages=[12]).outcome is Outcome.FAIL  # no child care question
    assert _student(dependent_ages=[12, 3]).outcome is Outcome.PASS
    # Single parent but not full time, or full time with a child of 12.
    assert (
        _student(single_parent=True, dependent_ages=[8], adequate_child_care=True).outcome
        is Outcome.FAIL
    )
    assert _student(single_parent=True, full_time=True, dependent_ages=[12]).outcome is Outcome.FAIL
    assert (
        _student(full_time=True, dependent_ages=[8], adequate_child_care=True).outcome
        is Outcome.FAIL
    )


def test_unknown_enrollment_leaves_the_rule_undecided() -> None:
    facts = SnapStudentFacts.model_validate({"person": "sam", "enrolled_half_time": None})
    assert Evaluator(PARAMS, DATES).evaluate(snap_student, facts).outcome is Outcome.UNKNOWN


@settings(max_examples=50, deadline=None)
@given(
    hours=st.decimals(min_value=0, max_value=40, places=2),
    more=st.decimals(min_value=0, max_value=20, places=2),
)
def test_more_work_never_hurts_a_student(hours: Decimal, more: Decimal) -> None:
    low = _student(weekly_work_hours=hours).outcome
    high = _student(weekly_work_hours=hours + more).outcome
    assert RANK[high] <= RANK[low]


def test_unknown_enrollment_is_not_judged_on_exemptions() -> None:
    trace = _student(enrolled_half_time=None)  # 22 and nothing else: would fail if enrolled
    assert trace.outcome is Outcome.UNKNOWN
    assert trace.find("weekly_work_hours") is None


def test_child_care_is_asked_only_for_the_youngest_dependent_aged_6_to_11() -> None:
    assert _student(dependent_ages=[3]).find("adequate_child_care") is None
    assert _student(dependent_ages=[6], adequate_child_care=True).outcome is Outcome.FAIL
    trace = _student(dependent_ages=[12, 8], adequate_child_care=False)
    assert trace.outcome is Outcome.PASS
    assert (
        _outcomes(trace)["Cares for a dependent under 12 without adequate child care"]
        is Outcome.PASS
    )
