"""SNAP work registration and the ABAWD time limit (#35). Worked cases are in
api/golden/snap/work_registration.yaml and abawd.yaml."""

from datetime import date
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.golden import repository_parameters
from app.rules import EvaluationDates, Evaluator, Outcome, facts_needed, facts_to_verify
from app.rules.programs.snap.work import (
    SnapWorkFacts,
    WorkViolation,
    snap_abawd_time_limit,
    snap_work_registration,
    snap_work_sanction,
)

PARAMS = repository_parameters()
DEC = EvaluationDates(benefit_month=date(2026, 12, 1))
USED = ["2026-09-01", "2026-10-01", "2026-11-01"]
RANK = {Outcome.PASS: 0, Outcome.UNKNOWN: 1, Outcome.FAIL: 2}


def _facts(**kw: Any) -> SnapWorkFacts:
    return SnapWorkFacts.model_validate({"person": "max", "age": 40, **kw})


def _registration(dates: EvaluationDates = DEC, **kw: Any):  # type: ignore[no-untyped-def]
    return Evaluator(PARAMS, dates).evaluate(snap_work_registration, _facts(**kw))


def _limit(dates: EvaluationDates = DEC, **kw: Any):  # type: ignore[no-untyped-def]
    return Evaluator(PARAMS, dates).evaluate(snap_abawd_time_limit, _facts(**kw))


def _sanction(dates: EvaluationDates = DEC, **kw: Any):  # type: ignore[no-untyped-def]
    violation = WorkViolation.model_validate({"person": "max", **kw})
    return Evaluator(PARAMS, dates).evaluate(snap_work_sanction, violation)


def _value(trace: Any, name: str) -> Any:
    found = trace.find(name)
    assert found is not None, name
    return found.value


def _outcomes(trace: Any) -> dict[str, Outcome]:
    return {c.label: c.outcome for c in trace.walk()}


@pytest.mark.parametrize(
    ("kw", "registrant"),
    [
        ({"age": 15}, False),
        ({"age": 15, "head_of_household": True}, False),
        ({"age": 16}, False),  # not the head of household
        ({"age": 16, "head_of_household": True}, True),
        ({"age": 17, "head_of_household": True, "in_school_or_training_half_time": True}, False),
        ({"age": 18}, True),
        ({"age": 59}, True),
        ({"unfit": True}, False),
        ({"disabled": True}, False),
        ({"complying_with_tanf_work": True}, False),
        ({"responsible_for_child_ages": [6]}, True),
        ({"cares_for_incapacitated": True}, False),
        ({"treatment_program": True}, False),
        ({"weekly_work_hours": 30}, False),
        ({"weekly_work_hours": 29, "weekly_earnings": "217.49"}, True),
        ({"unpaid_work_hours": 40}, True),  # only pay for work exempts
        ({"in_school_or_training_half_time": True}, False),
        ({"ssi_joint_applicant": True}, False),
    ],
)
def test_work_registration(kw: dict[str, Any], registrant: bool) -> None:
    trace = _registration(**kw)
    assert trace.outcome is Outcome.PASS
    assert _value(trace, "work_registrant") is registrant


@pytest.mark.parametrize(
    ("kw", "label"),
    [
        ({"age": 17}, "Under 18 or 65 or older"),
        ({"unfit": True}, "Physically or mentally unfit"),
        ({"disabled": True}, "Unfit, as disability benefits show"),
        ({"pregnant": True}, "Pregnant"),
        ({"indian": True}, "Indian, Urban Indian or California Indian"),
        ({"waived_area": True}, "Lives in a waived area"),
        ({"responsible_for_child_ages": [5]}, "Exempt under 7 U.S.C. 2015(d)(2)"),
        ({"workfare": True}, "Works or is in a work program 20 hours a week"),
    ],
)
def test_ways_past_the_limit(kw: dict[str, Any], label: str) -> None:
    trace = _limit(countable_months=USED, **kw)
    assert trace.outcome is Outcome.PASS
    assert _outcomes(trace)[label] is Outcome.PASS


def test_registration_exemptions_outside_2015_d_2_do_not_except_from_the_limit() -> None:
    assert _value(_registration(ssi_joint_applicant=True), "work_registrant") is False
    trace = _limit(countable_months=USED, ssi_joint_applicant=True)
    assert trace.outcome is Outcome.FAIL


def test_months_are_counted_only_in_the_period_and_before_this_month() -> None:
    trace = _limit(countable_months=["2026-08-01", "2026-09-01", "2026-12-01", "2027-01-01"])
    assert _value(trace, "countable_months_used") == 1
    assert trace.outcome is Outcome.PASS


def test_a_month_two_states_report_counts_once() -> None:
    twice = ["2026-09-01", "2026-09-30", "2026-10-01"]
    trace = _limit(countable_months=twice, extension_months=[])
    assert (_value(trace, "countable_months_used"), trace.outcome) == (2, Outcome.PASS)


def test_the_period_rolls_forward_with_the_clock() -> None:
    old = EvaluationDates(benefit_month=date(2026, 11, 1))
    assert _value(_limit(old), "time_limit_period") == "2026-09-01 to 2029-08-31"


def test_a_prorated_first_month_does_not_count() -> None:
    assert _value(_limit(full_month=False), "countable_month") is False
    # Nor does a month after the limit is used up.
    assert (
        _value(_limit(countable_months=USED, worked_80_hours_in_30_days=True), "countable_month")
        is False
    )


def test_the_extension_is_three_months_once() -> None:
    used = _limit(
        countable_months=USED,
        lost_regaining_work=True,
        extension_months=["2026-09-01", "2026-10-01", "2026-11-01"],
    )
    assert used.outcome is Outcome.FAIL
    assert used.reason_codes() == ["SNAP-ABAWD-TIME-LIMIT"]
    assert _limit(countable_months=USED, extension_months=["2026-11-01"]).outcome is Outcome.FAIL


@pytest.mark.parametrize(
    ("month", "outcome"),
    [(2, Outcome.PASS), (4, Outcome.PASS), (5, Outcome.FAIL)],
)
def test_the_extension_months_are_consecutive(month: int, outcome: Outcome) -> None:
    # 7 CFR 273.24(e): February to April, whether or not March was used.
    trace = _limit(
        EvaluationDates(benefit_month=date(2027, month, 1)),
        countable_months=USED,
        lost_regaining_work=True,
        extension_months=["2027-02-01"] if month > 2 else [],
    )
    assert trace.outcome is outcome


def test_unknown_age_leaves_the_limit_undecided() -> None:
    trace = _limit(age=None, countable_months=USED)
    assert trace.outcome is Outcome.UNKNOWN
    assert _value(trace, "subject_to_time_limit") is None
    pregnant = _limit(age=None, pregnant=True)
    assert pregnant.outcome is Outcome.PASS
    assert _value(pregnant, "countable_month") is False


@settings(max_examples=50, deadline=None)
@given(
    used=st.lists(st.sampled_from(USED), unique=True),
    hours=st.integers(min_value=0, max_value=40),
    more=st.integers(min_value=0, max_value=10),
    age=st.integers(min_value=16, max_value=70),
)
def test_more_work_or_fewer_months_used_never_hurts(
    used: list[str], hours: int, more: int, age: int
) -> None:
    worse = _limit(age=age, weekly_work_hours=hours, countable_months=used).outcome
    better = _limit(age=age, weekly_work_hours=hours + more, countable_months=used[1:]).outcome
    assert RANK[better] <= RANK[worse]


def test_undecided_registration_leaves_the_registrant_value_missing() -> None:
    trace = _registration(age=None)
    assert trace.outcome is Outcome.UNKNOWN
    assert _value(trace, "work_registrant") is None


def test_eighteen_is_subject_and_meeting_the_requirement_never_counts() -> None:
    assert _limit(age=18, countable_months=USED).outcome is Outcome.FAIL
    working = _limit(weekly_work_hours=20)
    assert _value(working, "subject_to_time_limit") is True
    assert _value(working, "countable_month") is False


# -- unanswered questions (#113) --------------------------------------------------------------

NOT_ASKED: dict[str, Any] = {
    "in_school_or_training_half_time": None,
    "unfit": None,
    "disabled": None,
    "complying_with_tanf_work": None,
    "responsible_for_child_ages": None,
    "cares_for_incapacitated": None,
    "unemployment_compensation": None,
    "treatment_program": None,
    "weekly_work_hours": None,
    "weekly_earnings": None,
    "ssi_joint_applicant": None,
    "pregnant": None,
    "indian": None,
    "waived_area": None,
    "unpaid_work_hours": None,
    "work_program_hours": None,
    "workfare": None,
    "countable_months": None,
    "worked_80_hours_in_30_days": None,
    "lost_regaining_work": None,
}
NOV = EvaluationDates(benefit_month=date(2026, 11, 1))


def test_nothing_is_asked_while_the_clock_is_too_young_for_the_limit() -> None:
    # The period began September 2026, so at most two months can have been used by November.
    trace = _limit(NOV, **NOT_ASKED)
    assert (trace.outcome, facts_needed(trace)) == (Outcome.PASS, [])
    assert _value(trace, "countable_months_at_most") == 2
    assert _value(trace, "subject_to_time_limit") is None
    assert _value(trace, "countable_month") is None  # still to be found out, not assumed


@pytest.mark.parametrize("month", [date(2027, 1, 1), date(2027, 9, 1), date(2029, 8, 1)])
def test_the_answers_are_still_needed_in_later_years(month: date) -> None:
    trace = _limit(EvaluationDates(benefit_month=month), **NOT_ASKED)
    assert trace.outcome is Outcome.UNKNOWN
    assert "countable_months_used" in {f.fact for f in facts_needed(trace)}


def test_from_the_fourth_month_of_the_clock_the_answers_are_needed() -> None:
    trace = _limit(DEC, **NOT_ASKED)
    assert trace.outcome is Outcome.UNKNOWN
    facts = facts_needed(trace)
    assert {f.person for f in facts} == {"max"}
    # Applying for SSI too exempts from registering, not from the limit.
    expected = {*NOT_ASKED, "countable_months_used"} - {"countable_months", "ssi_joint_applicant"}
    assert {f.fact for f in facts} == expected


@pytest.mark.parametrize(
    "known",
    [
        {"countable_months": USED[:2]},
        {"unfit": True},
        {"disabled": True},
        {"age": 65},
        {"household_member_ages": [13]},
        {"weekly_work_hours": 20},
        {"weekly_earnings": "217.50"},  # minimum wage for 30 hours: exempt from registration
        {"unpaid_work_hours": 20},
        {"work_program_hours": 20},
        {"workfare": True},
        {"responsible_for_child_ages": [5]},
    ],
)
def test_one_known_way_past_the_limit_is_enough(known: dict[str, Any]) -> None:
    trace = _limit(DEC, **{**NOT_ASKED, **known})
    assert (trace.outcome, facts_needed(trace)) == (Outcome.PASS, [])


def test_hours_short_of_the_requirement_still_leave_the_rest_to_ask() -> None:
    trace = _limit(DEC, **{**NOT_ASKED, "weekly_work_hours": 19})
    needed = {f.fact for f in facts_needed(trace)}
    assert {"unpaid_work_hours", "work_program_hours", "workfare"} <= needed
    assert "weekly_work_hours" not in needed


KINDS = ("weekly_work_hours", "unpaid_work_hours", "work_program_hours")


@pytest.mark.parametrize(
    ("hours", "shown", "outcome", "to_verify"),
    [
        # Verified ones are used when they are enough.
        ((20, 0, 20), ("unverified", "verified", "verified"), Outcome.PASS, []),
        ((12, 8, 8), ("verified", "unverified", "verified"), Outcome.PASS, []),
        ((20, 0, 5), ("verified", "verified", "discrepant"), Outcome.PASS, []),
        ((12, 8, 0), ("verified", "unverified", "verified"), None, ["unpaid_work_hours"]),
        ((7, 7, 6), ("verified", "verified", "unverified"), None, ["work_program_hours"]),
        # Too few, whatever is verified. A contradicted number could turn out to be higher.
        ((7, 7, 5), ("unverified", "unverified", "unverified"), Outcome.FAIL, []),
        ((7, 7, 5), ("discrepant", "verified", "verified"), None, ["weekly_work_hours"]),
    ],
)
def test_hours_of_every_kind_add_up_to_the_twenty(
    hours: tuple[int, ...], shown: tuple[str, ...], outcome: Outcome | None, to_verify: list[str]
) -> None:
    """7 CFR 273.24(a)(1)(iii), (2)(iv); 273.2(f)(1)(xiv)(A)."""
    records = {
        kind: {"source": "document", "verification": status}
        for kind, status in zip(KINDS, shown, strict=True)
    }
    worked = dict(zip(KINDS, hours, strict=True))
    trace = _limit(countable_months=USED, evidence=records, **worked)
    assert trace.outcome is (outcome or Outcome.PENDING_VERIFICATION)
    assert [f.fact for f in facts_to_verify(trace)] == to_verify


def test_whether_a_month_counts() -> None:
    def counts(**kw: Any) -> Any:
        return _value(_limit(NOV, **kw), "countable_month")

    assert counts() is True
    assert counts(weekly_work_hours=None) is None
    assert counts(weekly_work_hours=None, full_month=False) is False
    assert counts(unfit=None, weekly_work_hours=20) is False  # met either way


def test_either_enough_hours_or_enough_earnings_exempts_from_registration() -> None:
    assert _value(_registration(weekly_work_hours=30, weekly_earnings=None), "work_registrant") is (
        False
    )
    assert _value(
        _registration(weekly_work_hours=None, weekly_earnings="217.50"), "work_registrant"
    ) is (False)
    open_question = _registration(weekly_work_hours=10, weekly_earnings=None)
    assert [f.fact for f in facts_needed(open_question)] == ["weekly_earnings"]


# -- what another source contradicts (#145) --------------------------------------------------


def _doubt(name: str, verification: str = "discrepant") -> dict[str, Any]:
    return {"evidence": {name: {"source": "self_attested", "verification": verification}}}


@pytest.mark.parametrize(
    ("name", "yes", "no"),
    [
        ("unfit", True, False),
        ("disabled", True, False),
        ("complying_with_tanf_work", True, False),
        ("cares_for_incapacitated", True, False),
        ("unemployment_compensation", True, False),
        ("treatment_program", True, False),
        ("in_school_or_training_half_time", True, False),
        ("weekly_work_hours", 30, 29),
        ("weekly_earnings", "217.50", "217.49"),
    ],
)
def test_an_answer_exempts_from_registering_either_way_only_once_it_is_settled(
    name: str, yes: object, no: object
) -> None:
    """7 CFR 273.2(f)(4)(iv)."""
    for answer, registers in ((yes, False), (no, True)):
        doubtful = _registration(**{name: answer}, **_doubt(name))
        assert doubtful.outcome is Outcome.PENDING_VERIFICATION
        assert [f.fact for f in facts_to_verify(doubtful)] == [name]
        settled = _registration(**{name: answer}, **_doubt(name, "verified"))
        assert _value(settled, "work_registrant") is registers
        # With something else that is enough, nobody has to settle it.
        exempt = _registration(age=60, **{name: answer}, **_doubt(name))
        assert (exempt.outcome, facts_to_verify(exempt)) == (Outcome.PASS, [])


@pytest.mark.parametrize(
    ("doubted", "other"),
    [("weekly_work_hours", "weekly_earnings"), ("weekly_earnings", "weekly_work_hours")],
)
def test_enough_hours_or_earnings_that_nobody_doubts_settle_the_other(
    doubted: str, other: str
) -> None:
    work = {"weekly_work_hours": 30, "weekly_earnings": "217.50"}
    trace = _registration(**work, **_doubt(doubted))
    assert (trace.outcome, facts_to_verify(trace)) == (Outcome.PASS, [])
    # Enough only as reported: that is settled first, and the other is not asked about yet.
    trace = _registration(**work | {other: None}, **_doubt(doubted))
    assert (trace.outcome, facts_needed(trace)) == (Outcome.PENDING_VERIFICATION, [])
    assert [f.fact for f in facts_to_verify(trace)] == [doubted]


@pytest.mark.parametrize("used", [USED, USED[:2], []])
def test_how_many_months_were_used_is_settled_once_it_can_matter(used: list[str]) -> None:
    doubt = _doubt("countable_months_used")
    december = _limit(countable_months=used, **doubt)
    assert (december.outcome, december.reason_codes()) == (Outcome.PENDING_VERIFICATION, [])
    assert [f.fact for f in facts_to_verify(december)] == ["countable_months_used"]
    # By November the period has had two months, so nobody can have used three.
    november = _limit(NOV, countable_months=used, **doubt)
    assert (november.outcome, facts_to_verify(november)) == (Outcome.PASS, [])
    assert _value(november, "countable_months_at_most") == 2
    # Nor does it matter for someone who meets the requirement.
    works = _limit(countable_months=used, weekly_work_hours=20, **doubt)
    assert (works.outcome, facts_to_verify(works)) == (Outcome.PASS, [])


@pytest.mark.parametrize("name", ["pregnant", "indian", "waived_area", "workfare", "unfit"])
@pytest.mark.parametrize("answer", [True, False])
def test_nothing_lifts_the_time_limit_or_lets_it_run_out_while_it_is_in_doubt(
    name: str, answer: bool
) -> None:
    facts = {"countable_months": USED, name: answer}
    doubtful = _limit(**facts, **_doubt(name))
    assert (doubtful.outcome, doubtful.reason_codes()) == (Outcome.PENDING_VERIFICATION, [])
    assert [f.fact for f in facts_to_verify(doubtful)] == [name]
    settled = _limit(**facts, **_doubt(name, "verified"))
    assert settled.outcome is (Outcome.PASS if answer else Outcome.FAIL)


@pytest.mark.parametrize(
    ("name", "facts", "settled"),
    [
        ("countable_months_used", {}, Outcome.FAIL),
        ("lost_regaining_work", {"lost_regaining_work": True}, Outcome.PASS),
    ],
)
def test_the_months_used_and_the_work_lost_need_proof_only_if_contradicted(
    name: str, facts: dict[str, Any], settled: Outcome
) -> None:
    facts = {"countable_months": USED, **facts}
    assert _limit(**facts, **_doubt(name)).outcome is Outcome.PENDING_VERIFICATION
    for enough in ("verified", "unverified"):
        assert _limit(**facts, **_doubt(name, enough)).outcome is settled


def test_nobody_with_no_violation_on_record_is_sanctioned() -> None:
    trace = _sanction()
    assert trace.outcome is Outcome.PASS
    assert _value(trace, "disqualified_until") is None


def test_a_violation_that_has_not_been_verified_bars_nobody() -> None:
    facts = {"kind": "noncompliance", "occurrence": 1, "violation_date": "2026-11-15"}
    november = EvaluationDates(benefit_month=date(2026, 11, 1))
    doubtful = _sanction(november, **facts, **_doubt("kind"))
    assert (doubtful.outcome, doubtful.reason_codes()) == (Outcome.PASS, [])
    settled = _sanction(november, **facts, **_doubt("kind", "verified"))
    assert settled.outcome is Outcome.FAIL


@pytest.mark.parametrize(
    ("occurrence", "while_barred", "disqualified_through"),
    [
        (1, date(2026, 11, 1), date(2026, 11, 30)),
        (2, date(2026, 12, 1), date(2027, 1, 31)),
        (3, date(2027, 1, 1), date(2027, 4, 30)),
        (4, date(2027, 1, 1), date(2027, 4, 30)),
    ],
)
def test_each_occurrence_bars_the_minimum_period(
    occurrence: int, while_barred: date, disqualified_through: date
) -> None:
    trace = _sanction(
        EvaluationDates(benefit_month=while_barred),
        kind="noncompliance",
        occurrence=occurrence,
        violation_date="2026-11-15",
    )
    assert trace.outcome is Outcome.FAIL
    assert trace.reason_codes() == ["SNAP-DISQ-WORK"]
    assert _value(trace, "disqualified_until") == disqualified_through


@given(occurrence=st.integers(min_value=1, max_value=5), more=st.integers(min_value=1, max_value=5))
@settings(deadline=None)
def test_a_later_occurrence_never_ends_the_sanction_sooner(occurrence: int, more: int) -> None:
    facts = {"kind": "noncompliance", "violation_date": "2026-01-15"}
    earlier = _value(_sanction(DEC, occurrence=occurrence, **facts), "disqualified_until")
    later = _value(_sanction(DEC, occurrence=occurrence + more, **facts), "disqualified_until")
    assert later >= earlier


def test_good_cause_or_being_exempt_excuses_every_kind_of_violation() -> None:
    for kind in ("noncompliance", "voluntary_quit", "reduced_hours"):
        base = {"kind": kind, "occurrence": 1, "violation_date": "2026-11-15"}
        assert _sanction(**base, good_cause=True).outcome is Outcome.PASS
        assert _sanction(**base, exempt=True).outcome is Outcome.PASS


def test_compliance_before_the_minimum_period_does_not_shorten_it() -> None:
    on_time = _sanction(
        EvaluationDates(benefit_month=date(2026, 11, 1)),
        kind="noncompliance",
        occurrence=1,
        violation_date="2026-11-15",
        compliance_date="2026-11-20",
    )
    assert _value(on_time, "disqualified_until") == date(2026, 11, 30)


def test_compliance_after_the_minimum_period_extends_it() -> None:
    late = _sanction(
        EvaluationDates(benefit_month=date(2026, 12, 1)),
        kind="noncompliance",
        occurrence=1,
        violation_date="2026-11-15",
        compliance_date="2026-12-20",
    )
    assert late.outcome is Outcome.FAIL
    assert _value(late, "disqualified_until") == date(2026, 12, 31)
