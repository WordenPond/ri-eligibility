"""SNAP citizenship and immigration status, and the student rule (#33). Worked cases are in
api/golden/snap/immigration.yaml and student.yaml."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.golden import repository_parameters
from app.rules import EvaluationDates, Evaluator, Outcome, facts_needed, facts_to_verify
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
        ({"disabled": True}, "Receives disability benefits"),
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
        ("disabled", "Unfit, as disability benefits show"),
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


# -- verification and unanswered questions (#113) -------------------------------------------


def _needed(trace: Any) -> list[str]:
    facts = facts_needed(trace)
    assert all(f.person in ("ana", "sam") for f in facts)
    return [f.fact for f in facts]


@pytest.mark.parametrize(
    ("status", "verification", "outcome"),
    [
        # Citizenship is verified only when it is questionable (RICR 1.6.7(E)(1)).
        ("citizen", "unverified", Outcome.PASS),
        ("national", "unverified", Outcome.PASS),
        # A status that could qualify the person must be verified (273.2(f)(1)(ii)(A)) ...
        ("cofa", "unverified", Outcome.PENDING_VERIFICATION),
        ("cuban_haitian_entrant", "discrepant", Outcome.PENDING_VERIFICATION),
        ("cofa", "verified", Outcome.PASS),
        # ... but waiting for the answer may not hold up benefits ((B)(1)).
        ("cofa", "pending", Outcome.PASS),
        # Nobody is asked to prove a status that does not qualify.
        ("undocumented", "unverified", Outcome.FAIL),
        ("refugee", "unverified", Outcome.FAIL),
    ],
)
def test_only_a_status_that_could_qualify_is_verified(
    status: str, verification: str, outcome: Outcome
) -> None:
    trace = _status(status=status, verification=verification)
    assert trace.outcome is outcome
    to_verify = [(f.fact, f.person) for f in facts_to_verify(trace)]
    pending = outcome is Outcome.PENDING_VERIFICATION
    assert to_verify == ([("immigration_status", "ana")] if pending else [])


def test_an_unverified_permanent_resident() -> None:
    meets = _status(**{**LPR, "military_connection": True, "verification": "unverified"})
    assert meets.outcome is Outcome.PENDING_VERIFICATION
    # Meeting no condition ends it: verifying the status would change nothing.
    short = _status(**{**LPR, "verification": "unverified"})
    assert (short.outcome, facts_to_verify(short)) == (Outcome.FAIL, [])


@pytest.mark.parametrize(
    ("since", "shown", "outcome"),
    [
        ("2021-11-01", "verified", Outcome.PASS),  # five years in November 2026, to the day
        ("2021-11-01", "unverified", Outcome.PENDING_VERIFICATION),
        ("2021-11-02", "unverified", Outcome.FAIL),  # proof would change nothing
    ],
)
def test_since_when_they_qualify_is_verified_when_it_is_long_enough(
    since: str, shown: str, outcome: Outcome
) -> None:
    record = {"source": "document", "verification": shown}
    facts = {**LPR, "qualified_since": since, "verification": "verified"}
    trace = _status(**facts, evidence={"qualified_since": record})
    assert trace.outcome is outcome
    pending = outcome is Outcome.PENDING_VERIFICATION
    assert [f.fact for f in facts_to_verify(trace)] == (["qualified_since"] if pending else [])


NOT_ASKED = {
    "earlier_statuses": None,
    "groups": None,
    "qualified_since": None,
    "work_quarters": None,
    "disabled": None,
    "military_connection": None,
    "lawfully_residing_on_august_22_1996": None,
}


def test_what_a_permanent_resident_was_not_asked_is_needed() -> None:
    trace = _status(status="lpr", birth_date="1980-01-01", **NOT_ASKED)
    assert trace.outcome is Outcome.UNKNOWN
    assert _needed(trace) == [
        "earlier_statuses",
        "exempt_groups",
        "qualified_since",
        "work_quarters",
        "disabled",
        "military_connection",
    ]  # too young in 1996 for the last condition, so not where they lived then
    assert _status(status=None).outcome is Outcome.UNKNOWN
    assert _needed(_status(status=None)) == ["immigration_status"]


@pytest.mark.parametrize(
    "known",
    [
        {"earlier_statuses": ["refugee"]},
        {"groups": ["hmong_or_highland_lao"]},
        {"qualified_since": "2021-11-01"},
        {"work_quarters": 40},
        {"disabled": True},
        {"birth_date": "2010-01-01"},
    ],
)
def test_one_condition_known_to_be_met_is_enough(known: dict[str, Any]) -> None:
    facts = {"status": "lpr", "birth_date": "1980-01-01", **NOT_ASKED, **known}
    assert _status(**facts).outcome is Outcome.PASS


def test_a_known_earlier_status_that_does_not_exempt_leaves_the_groups_to_ask() -> None:
    trace = _status(**{**LPR, "earlier_statuses": ["parolee"], "groups": None})
    assert (trace.outcome, _needed(trace)) == (Outcome.UNKNOWN, ["exempt_groups"])


@pytest.mark.parametrize(
    "known",
    [
        {"age": 17},
        {"age": 50},
        {"age": 22, "unfit": True},
        {"age": 22, "disabled": True},
        {"age": 22, "receives_tanf": True},
    ],
)
def test_enrollment_is_not_asked_of_people_the_student_rule_cannot_touch(
    known: dict[str, Any],
) -> None:
    trace = _student(enrolled_half_time=None, **known)
    assert (trace.outcome, _needed(trace)) == (Outcome.PASS, [])


def test_only_enrollment_is_asked_until_it_is_known() -> None:
    unasked: dict[str, Any] = {
        "full_time": None,
        "unfit": None,
        "disabled": None,
        "receives_tanf": None,
        "weekly_work_hours": None,
        "weekly_earnings": None,
        "work_study": None,
        "on_the_job_training": None,
        "training_program_placement": None,
        "dependent_ages": None,
        "single_parent": None,
    }
    assert _needed(_student(enrolled_half_time=None, **unasked)) == ["enrolled_half_time"]
    student = _student(**unasked)
    assert student.outcome is Outcome.UNKNOWN
    assert sorted(_needed(student)) == sorted(unasked)
    # With no dependents, being a single parent or full-time does not come into it.
    childless = _student(**{**unasked, "dependent_ages": []})
    assert "dependent_ages" not in _needed(childless)


# -- what another source contradicts (#145) --------------------------------------------------


def _record(verification: str) -> dict[str, str]:
    return {"source": "self_attested", "verification": verification}


@pytest.mark.parametrize(
    ("facts", "settled"),
    [
        ({"status": "citizen"}, Outcome.PASS),
        ({"status": "refugee"}, Outcome.FAIL),  # no longer one that qualifies
        ({"status": "undocumented"}, Outcome.FAIL),
        ({**LPR, "work_quarters": 40}, Outcome.PASS),
        (LPR, Outcome.FAIL),  # with another status the conditions would not matter
    ],
)
def test_no_status_decides_anything_while_another_source_contradicts_it(
    facts: dict[str, Any], settled: Outcome
) -> None:
    """7 CFR 273.2(f)(4)(iv)."""
    doubtful = _status(**facts, verification="discrepant")
    assert (doubtful.outcome, doubtful.reason_codes()) == (Outcome.PENDING_VERIFICATION, [])
    assert [f.fact for f in facts_to_verify(doubtful)] == ["immigration_status"]
    assert _status(**facts, verification="verified").outcome is settled


def test_what_a_permanent_resident_was_not_asked_is_needed_while_the_status_is_in_doubt() -> None:
    trace = _status(status="lpr", birth_date="1980-01-01", verification="discrepant", **NOT_ASKED)
    assert trace.outcome is Outcome.UNKNOWN
    assert "work_quarters" in _needed(trace)


@pytest.mark.parametrize(("enrolled", "settled"), [(True, Outcome.FAIL), (False, Outcome.PASS)])
def test_whether_someone_is_a_student_is_settled_unless_they_are_exempt(
    enrolled: bool, settled: Outcome
) -> None:
    def student(verification: str, **about: Any) -> Any:
        record = {"enrolled_half_time": _record(verification)}
        return _student(enrolled_half_time=enrolled, evidence=record, **about)

    doubtful = student("discrepant")
    assert (doubtful.outcome, doubtful.reason_codes()) == (Outcome.PENDING_VERIFICATION, [])
    assert [f.fact for f in facts_to_verify(doubtful)] == ["enrolled_half_time"]
    assert student("verified").outcome is settled
    for exempt in ({"age": 50}, {"weekly_work_hours": 20}, {"work_study": True}):
        trace = student("discrepant", **exempt)
        assert (trace.outcome, facts_to_verify(trace)) == (Outcome.PASS, [])
    # What else nobody has said matters to a student. Someone who says they are none only has to
    # show that first.
    asked = student("discrepant", work_study=None)
    waits_for = (Outcome.UNKNOWN, ["work_study"]) if enrolled else (doubtful.outcome, [])
    assert (asked.outcome, _needed(asked)) == waits_for


def test_a_contradicted_record_that_does_not_say_if_someone_is_enrolled_is_asked_only_that() -> (
    None
):
    record = {"enrolled_half_time": _record("discrepant")}
    trace = _student(enrolled_half_time=None, work_study=None, evidence=record)
    assert (trace.outcome, _needed(trace)) == (Outcome.UNKNOWN, ["enrolled_half_time"])


@pytest.mark.parametrize(
    ("name", "yes", "no", "about"),
    [
        ("unfit", True, False, {}),
        ("disabled", True, False, {}),
        ("receives_tanf", True, False, {}),
        ("weekly_work_hours", 20, 19, {}),
        ("work_study", True, False, {}),
        ("on_the_job_training", True, False, {}),
        ("training_program_placement", True, False, {}),
        ("adequate_child_care", False, True, {"dependent_ages": [8]}),
        (
            "full_time",
            True,
            False,
            {"dependent_ages": [8], "adequate_child_care": True} | {"single_parent": True},
        ),
        ("weekly_earnings", 145, 144, {"self_employed": True, "weekly_work_hours": 20}),
    ],
)
def test_an_answer_about_a_student_counts_either_way_only_once_it_is_settled(
    name: str, yes: object, no: object, about: dict[str, Any]
) -> None:
    for answer, settled in ((yes, Outcome.PASS), (no, Outcome.FAIL)):
        facts = about | {name: answer}
        doubtful = _student(**facts, evidence={name: _record("discrepant")})
        assert doubtful.outcome is Outcome.PENDING_VERIFICATION
        assert [f.fact for f in facts_to_verify(doubtful)] == [name]
        assert _student(**facts, evidence={name: _record("verified")}).outcome is settled
        # With something else that is enough, nobody has to settle it.
        enough = {"unfit": True} if name != "unfit" else {"work_study": True}
        exempt = _student(**facts | enough, evidence={name: _record("discrepant")})
        assert (exempt.outcome, facts_to_verify(exempt)) == (Outcome.PASS, [])


def test_how_much_someone_studies_is_settled_only_for_a_single_parent() -> None:
    def studies(**about: Any) -> list[str]:
        record = {"full_time": _record("discrepant")}
        trace = _student(full_time=False, dependent_ages=[8], evidence=record, **about)
        return [f.fact for f in facts_to_verify(trace)]

    assert studies(adequate_child_care=True, single_parent=True) == ["full_time"]
    assert studies(adequate_child_care=True, single_parent=False) == []
