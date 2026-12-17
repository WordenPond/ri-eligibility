"""SNAP eligibility from the facts on record (#113). Worked households are in
api/golden/snap/eligibility.yaml and member.yaml.

The property tests make up applications with any mix of answers, and check what the rule
promises: a missing answer never decides anything, and every question can be answered.
"""

import copy
import itertools
import json
import uuid
from collections.abc import Callable
from datetime import date
from itertools import product
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import event, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from app.db.temporal import EvidenceSource, VerificationStatus
from app.golden import repository_parameters
from app.models.household import LivingArrangement
from app.models.status import ImmigrationStatus
from app.rules import (
    Criterion,
    EvaluationDates,
    Evaluator,
    Outcome,
    Recorded,
    RelevantDate,
    RuleContext,
    facts_left_out,
)
from app.rules.programs.snap.eligibility import (
    FACILITIES,
    NOT_VERIFIED,
    PLACES,
    STATUSES,
    ReportedLiving,
    SnapEligibilityFacts,
    SnapMemberFacts,
    _ways_to_turn_out,
    snap_age,
    snap_eligibility,
)
from app.rules.programs.snap.facts import FACTS
from app.rules.programs.snap.household import Arrangement, Ineligibility, Institution

PARAMS = repository_parameters()
P, U, W, F = Outcome.PASS, Outcome.UNKNOWN, Outcome.PENDING_VERIFICATION, Outcome.FAIL
VERIFIED, UNVERIFIED = {"verification": "verified"}, {"verification": "unverified"}
CONTRADICTED = {"verification": "discrepant"}  # by another source
Raw = dict[str, Any]


def _decide(facts: Raw, applied: date = date(2026, 11, 2), month: date | None = None) -> Criterion:
    month = month or applied.replace(day=1)
    dates = EvaluationDates(application_date=applied, benefit_month=month)
    subject = SnapEligibilityFacts.model_validate(facts)
    return Evaluator(PARAMS, dates).evaluate(snap_eligibility, subject)


def _person(id: str, **kw: Any) -> Raw:
    """An adult citizen with every answer on record."""
    return {
        "id": id,
        "birth_date": "1990-05-01",
        "status": {"status": "us_citizen"},
        "living_arrangement": "private_residence",
        "living": {"arrangement": "none"},
        "ssn": "provided",
        "disqualifications": [],
        "enrollment": {"enrollment": "not_enrolled"},
    } | kw


def _case(*people: Raw, **kw: Any) -> Raw:
    ids = [p["id"] for p in people]
    return {
        "applicant": ids[0],
        "people": list(people),
        "relationships": [],
        "living_together": [ids],
        "purchase_and_prepare_together": [ids],
        "income": [],
        "expenses": [],
        "resources": [],
        "circumstances": {"farmworker": False},
    } | kw


def _beyond_reach(facts: Raw) -> Raw:
    """The household with Zed, who was disqualified for an intentional program violation. Since
    every household has the TANF-funded service (RICR 1.5.1(A)(7), (H)(1)(a); C19), the limits of
    130%, of net income and of resources apply only where nothing can make a household
    categorically eligible (RICR 1.4(G)(1)(a), 1.5.1(G)). Zed has nothing and takes no part, so
    nothing else changes: only he is among those who cannot take part."""
    zed = _person("zed", disqualifications=["intentional_program_violation"])
    head = facts["applicant"]

    def joined(groups: list[list[str]]) -> list[list[str]]:
        return [[*group, "zed"] if head in group else group for group in groups]

    return facts | {
        "people": [*facts["people"], zed],
        "living_together": joined(facts["living_together"]),
        "purchase_and_prepare_together": joined(facts["purchase_and_prepare_together"]),
    }


def _income(person: str, type: str, amount: object, **kw: Any) -> Raw:
    return (
        {"person": person, "type": type, "amount": amount, "frequency": "monthly"} | VERIFIED | kw
    )


def _over_the_service(ssi: int = 900) -> list[Raw]:
    """Ana's SSI, and a pension that puts a couple over 200% of the poverty line. Then the
    TANF-funded service every household has can't lift the limits (C19), and only everyone
    receiving assistance can (7 CFR 273.2(j)(2)(i), (ix))."""
    return [_income("ana", "ssi", ssi), _income("ana", "pension", 2800)]


def _rent(amount: object, paid_by: str = "ana", **kw: Any) -> Raw:
    return {"type": "rent", "amount": amount, "frequency": "monthly", "paid_by": paid_by} | kw


def _owned(type: str, value: object, person: str = "ana", **kw: Any) -> Raw:
    return {"type": type, "value": value, "owners": [{"person": person}]} | VERIFIED | kw


def _value(trace: Criterion, name: str) -> Any:
    """A value at the top of the determination; None when it is not given."""
    return next((i.value for i in trace.inputs if i.name == name), None)


def _needed(trace: Criterion) -> list[tuple[str, str | None]]:
    return [(f["fact"], f["person"]) for f in _value(trace, "facts_needed")]


def _to_verify(trace: Criterion) -> list[tuple[str, str | None]]:
    return [(f["fact"], f["person"]) for f in _value(trace, "facts_to_verify")]


def _steps(trace: Criterion) -> list[str]:
    """The steps of the assessment the decision rests on."""
    assessment = next(n for n in trace.walk() if n.rule and n.rule.id == "snap.assessment")
    return [step.label for step in assessment.children[0].children]


STUDENT_CODE = "SNAP-STUDENT-INELIGIBLE"
STUDENT = {
    "level": "post_secondary",
    "enrollment": "full_time",
    "work_study": False,
    "on_the_job_training": False,
    "training_program_placement": False,
}

# Someone not working who has used the three months, and what else there is to ask.
OUT_OF_MONTHS = {
    "unfit": False,
    "complying_with_ri_works": False,
    "cares_for_incapacitated": False,
    "unemployment_claim": False,
    "other_exemption": False,
    "unpaid_hours": 0,
    "program_hours": 0,
    "workfare": False,
    "indian": False,
    "waived_area": False,
    "countable_months": ["2026-09-01", "2026-10-01", "2026-11-01"],
    "worked_80_hours_in_30_days": False,
    "lost_regaining_work": False,
}


# -- who is in the household --------------------------------------------------------------


@pytest.mark.parametrize(
    ("born", "applied", "age"),
    [
        (date(1966, 12, 31), date(2026, 11, 2), 59),
        (date(1966, 12, 31), date(2026, 12, 1), 60),
        (date(1966, 12, 31), date(2026, 12, 31), 60),
        (date(1966, 12, 31), date(2027, 12, 30), 60),  # only 60 is counted early
        (date(1967, 1, 1), date(2026, 12, 31), 59),  # the next month is too late
    ],
)
def test_turning_60_in_the_month_of_application_already_counts(
    born: date, applied: date, age: int
) -> None:
    assert snap_age(born, applied, 60) == age


# -- a later month of the certification period (#149) ------------------------------------------


@pytest.mark.parametrize(
    ("month", "age"),
    [
        (date(2026, 11, 1), 17),
        (date(2027, 2, 1), 17),  # the birthday is on February 2
        (date(2027, 3, 1), 18),
    ],
)
def test_ages_are_those_of_the_month_that_is_decided(month: date, age: int) -> None:
    trace = _decide(_case(_person("ana"), _person("leo", birth_date="2009-02-02")), month=month)
    ages = [i.value for n in trace.walk() for i in n.inputs if i.name == "age[leo]"]
    assert set(ages) == {age}


def test_a_later_month_has_no_first_month_and_no_expedited_service() -> None:
    """The same household gets the same, for the same certification period."""
    facts = _couple(**WORKS)
    first, later = _decide(facts), _decide(facts, month=date(2027, 2, 1))
    assert first.outcome is P
    only_at_first = ("initial_month_allotment", "issued_with_next_month", "expedited")
    for name in only_at_first:
        assert _value(first, name) is not None
        assert _value(later, name) is None
    for name in ("monthly_allotment", "certification_start", "certification_end"):
        assert _value(later, name) == _value(first, name) is not None
    assert later.outcome is first.outcome


def test_good_cause_for_having_no_number_runs_out() -> None:
    """The month of application and one more (273.6(d)). After that they have to be asked."""
    facts = _case(_person("ana"), _person("ben", ssn="good_cause", ssn_record=VERIFIED))
    december, january = (_decide(facts, month=date(y, m, 1)) for y, m in ((2026, 12), (2027, 1)))
    assert ("ssn", "ben") not in _needed(december)
    assert ("ssn", "ben") in _needed(january)
    assert january.outcome is U


def test_every_status_and_living_arrangement_is_placed_or_asked_about() -> None:
    assert set(ImmigrationStatus) - set(STATUSES) == {ImmigrationStatus.AMERICAN_INDIAN_BORN_ABROAD}
    assert set(LivingArrangement) - set(PLACES) == {
        LivingArrangement.HOSPITAL,
        LivingArrangement.ASSISTED_LIVING,
        LivingArrangement.GROUP_HOME,
        LivingArrangement.OTHER,
    }


@pytest.mark.parametrize(
    "arrangement", [None, "hospital", "assisted_living", "group_home", "other"]
)
def test_what_kind_of_place_it_is_is_asked_when_the_address_does_not_say(
    arrangement: str | None,
) -> None:
    ana = _person("ana", living_arrangement=arrangement)
    asked = _decide(_case(ana))
    assert (asked.outcome, _needed(asked)) == (U, [("living_arrangement", "ana")])
    outcomes = {}
    for place in FACILITIES:
        ana["living"] = {"arrangement": "none", "place": place}
        outcomes[place] = _decide(_case(ana)).outcome
    assert outcomes == {"home": P, "institution": F, "exempt_facility": P}


def test_a_member_away_in_an_institution_is_not_in_the_household() -> None:
    def decide(**ben: Any) -> Criterion:
        return _decide(
            _case(
                _person("ana"),
                _person("ben", **ben),
                relationships=[_relation("spouse", "ana", "ben")],
                income=[_income("ana", "wages", 900), _income("ben", "wages", 900)],
            )
        )

    at_home = {"arrangement": "none", "place": "home"}
    # Nothing on record about ben's place: ana says they live together, and where.
    for here in (
        {},
        {"living_arrangement": None},
        {"living_arrangement": "other", "living": at_home},
    ):
        trace = decide(**here)
        assert (_value(trace, "household"), _value(trace, "gross_income")) == (["ana", "ben"], 1800)
    away = decide(living_arrangement="incarcerated")
    assert (away.outcome, _value(away, "household")) == (P, ["ana"])
    assert (_value(away, "gross_income"), _value(away, "snap_household_size")) == (900, 1)
    # A record of a place that may or may not be an institution has to be settled first.
    asked = decide(living_arrangement="hospital", ssn=None)
    assert (asked.outcome, _needed(asked)) == (U, [("living_arrangement", "ben")])


def test_a_stay_in_a_facility_outweighs_the_home_address() -> None:
    ana = _person("ana", stay="nursing_facility")
    assert _decide(_case(ana)).reason_codes() == ["SNAP-HH-RESIDENCE"]
    ana["stay"] = "other"  # a kind of facility that may or may not be an institution
    assert _needed(_decide(_case(ana))) == [("living_arrangement", "ana")]
    ana["living"] = {"arrangement": "none", "place": "home"}
    assert _decide(_case(ana)).outcome is P


def test_what_was_found_out_about_a_place_outweighs_the_kind_of_address() -> None:
    ana = _person("ana", living_arrangement="nursing_facility")
    assert _decide(_case(ana)).reason_codes() == ["SNAP-HH-RESIDENCE"]
    ana["living"] = {"arrangement": "none", "place": "home"}
    assert _decide(_case(ana)).outcome is P


def test_sharing_meals_with_someone_unrelated_asks_how_they_live_together() -> None:
    people = [_person(p, living=None) for p in ("ana", "ben")]
    trace = _decide(_case(*people))
    assert (trace.outcome, _needed(trace)) == (U, [("arrangement", "ana"), ("arrangement", "ben")])
    assert _value(trace, "household") is None
    # A boarder is asked whether what they pay for meals is reasonable, and may be included.
    ana, ben = _person("ana"), _person("ben", living={"arrangement": "boarder"})
    asked = _decide(_case(ana, ben))
    assert _needed(asked) == [("pays_reasonable_board", "ben")]
    for living, household in (
        ({"pays_reasonable_board": True}, None),  # it depends on what the household wants
        ({"pays_reasonable_board": True, "joins_household": False}, ["ana"]),
        ({"pays_reasonable_board": False}, ["ana", "ben"]),
        ({"pays_reasonable_board": True, "joins_household": True}, ["ana", "ben"]),
    ):
        ben["living"] = {"arrangement": "boarder"} | living
        assert _value(_decide(_case(ana, ben)), "household") == household


FOSTER = {"arrangement": "foster"}
BOARDS = {"arrangement": "boarder", "pays_reasonable_board": True}


def _hosting(*arrangements: Raw, wages: int, **kw: Any) -> Raw:
    """Ana with one person for each of the arrangements. Nothing could lift the limits: Zed is
    with them (``_beyond_reach``)."""
    others = [_person(f"kid{n}", living=living) for n, living in enumerate(arrangements)]
    kw = {"income": [_income("ana", "wages", wages)]} | kw
    return _beyond_reach(_case(_person("ana"), *others, **kw))


def _choices(trace: Criterion) -> list[tuple[list[str], str, str | None]]:
    rows = _value(trace, "household_choices")
    return [(r["included"], r["outcome"], r["monthly_allotment"]) for r in rows]


@pytest.mark.parametrize("living", [FOSTER, BOARDS, FOSTER | {"pays_reasonable_board": False}])
@pytest.mark.parametrize("meals", [["ana", "kid0"], ["ana"]])
def test_a_household_is_asked_whether_to_include_someone_before_it_is_denied(
    living: Raw, meals: list[str]
) -> None:
    facts = _hosting(living, wages=1800, purchase_and_prepare_together=[meals])
    asked = _decide(facts)
    assert (asked.outcome, _needed(asked)) == (U, [("joins_household", "kid0")])
    # For two: 1,800 - 360 - 217 = 1,223; 562 - 367. For one, 1,800 is over 1,729.
    assert _choices(asked) == [([], "fail", None), (["kid0"], "pass", "195")]
    assert _value(asked, "monthly_allotment") is _value(asked, "household") is None
    assert asked.reason_codes() == []
    facts["people"][1]["living"] = living | {"joins_household": False}
    said_no = _decide(facts)
    assert (said_no.outcome, said_no.reason_codes()) == (F, ["SNAP-GROSS-OVER"])
    facts["people"][1]["living"] = living | {"joins_household": True}
    said_yes = _decide(facts)
    assert (said_yes.outcome, _value(said_yes, "monthly_allotment")) == (P, 195)
    assert _value(said_yes, "household_choices") is _value(said_no, "household_choices") is None


def test_nothing_is_asked_about_someone_before_the_household_wants_to_include_them() -> None:
    facts = _hosting(FOSTER, wages=1800)
    facts["people"][1] = {"id": "kid0", "birth_date": None, "status": None, "living": FOSTER}
    asked = _decide(facts)
    assert _needed(asked) == [("joins_household", "kid0")]
    assert _choices(asked) == [([], "fail", None), (["kid0"], "unknown", None)]
    facts["people"][1]["living"] = FOSTER | {"joins_household": True}
    assert _needed(_decide(facts)) == [("birth_date", "kid0")]


NO_CHOICE = "Whether the household wants to include a foster child or a boarder, which makes no "
NO_CHOICE += "difference"


def test_a_choice_that_changes_nothing_is_not_asked_for() -> None:
    labels = []
    for facts in (
        _hosting(FOSTER, wages=9000),  # over every limit, for one and for two
        _hosting(FOSTER, wages=1000, living_together=[["ana"], ["kid0"]]),
    ):
        trace = _decide(facts)
        assert trace.outcome in (P, F)
        assert _value(trace, "household_choices") is None
        labels.append([c.label for c in trace.children[0].children])
    assert all(NO_CHOICE in found for found in labels)
    # Nobody can ask for it on an application about the boarder alone.
    alone = _decide(_case(_person("ana", living=BOARDS)))
    assert alone.reason_codes() == ["SNAP-HH-BOARDER"]


def test_what_else_is_open_is_asked_together_with_the_choice() -> None:
    facts = _hosting(FOSTER, wages=1000)
    facts["income"][0]["verification"] = "unverified"
    facts["circumstances"]["farmworker"] = None
    trace = _decide(facts)
    expected = [("joins_household", "kid0"), ("migrant_or_seasonal_farmworker", None)]
    expected += [("destitute_migrant", None)]  # for expedited service
    assert (trace.outcome, _needed(trace)) == (U, expected)
    assert _to_verify(trace) == [("income", "ana")]


def test_nothing_is_said_about_the_choice_before_the_household_is_known() -> None:
    """Whether it makes a difference only shows once it is known how Ana lives there herself."""
    facts = _hosting(FOSTER, wages=1800)
    facts["people"][0]["living"] = None
    trace = _decide(facts)
    assert (trace.outcome, _needed(trace)) == (U, [("arrangement", "ana")])
    assert NO_CHOICE not in [step.label for step in trace.walk()]
    assert _value(trace, "household_choices") is None


def test_each_person_is_a_choice_of_its_own() -> None:
    """Two are needed for 2,400: 2,345 is the limit for two people, and 2,960 for three."""
    trace = _decide(_hosting(FOSTER, BOARDS, wages=2400))
    assert _needed(trace) == [("joins_household", "kid0"), ("joins_household", "kid1")]
    assert [(who, outcome) for who, outcome, _ in _choices(trace)] == [
        ([], "fail"),
        (["kid0"], "fail"),
        (["kid1"], "fail"),
        (["kid0", "kid1"], "pass"),
    ]
    # Whoever lives elsewhere changes nothing, so only the other one is asked about.
    homes = {"living_together": [["ana", "kid0"], ["kid1"]]}
    trace = _decide(_hosting(FOSTER, FOSTER, wages=1800, **homes))
    assert _needed(trace) == [("joins_household", "kid0")]
    assert [who for who, *_ in _choices(trace)] == [[], ["kid0"]]


def test_with_many_people_the_household_is_asked_without_trying_everything() -> None:
    facts = _hosting(*[FOSTER] * 5, wages=90_000)
    trace = _decide(facts)
    assert (trace.outcome, len(_needed(trace))) == (U, 5)
    assert [(len(who), outcome) for who, outcome, _ in _choices(trace)] == [
        (0, "fail"),
        (5, "fail"),
    ]
    four = _decide(_hosting(*[FOSTER] * 4, wages=90_000))
    assert four.outcome is F
    # Nor while another source has different information, with more than one person.
    for people, outcome in ((1, F), (2, U)):
        facts = _hosting(*[FOSTER] * people, wages=90_000)
        facts["people"][1]["lives_with_record"] = CONTRADICTED
        assert _decide(facts).outcome is outcome


def test_a_choice_stays_open_while_another_source_contradicts_that_they_live_there() -> None:
    """Nobody is turned down over a child who may live there and could be included."""
    facts = _hosting(FOSTER, wages=1800, living_together=[["ana"], ["kid0"]])
    assert _decide(facts).outcome is F
    facts["people"][1]["lives_with_record"] = CONTRADICTED
    trace = _decide(facts)
    assert trace.outcome is U
    assert _needed(trace) == [("joins_household", "kid0")]


def test_a_boarder_can_be_included_by_those_they_live_with() -> None:
    facts = _hosting(wages=0, income=[]) | {
        "people": [_person("ana", living=FOSTER), _person("tom")]
    }
    facts |= {
        "living_together": [["ana", "tom"]],
        "purchase_and_prepare_together": [["ana", "tom"]],
    }
    trace = _decide(facts)
    assert _needed(trace) == [("joins_household", "ana")]
    assert _choices(trace) == [([], "fail", None), (["ana"], "pass", "562")]


def test_people_who_do_not_share_meals_are_neither_counted_nor_asked_about() -> None:
    sam = {"id": "sam", "birth_date": None, "status": None}
    facts = _case(_person("ana"), sam, purchase_and_prepare_together=[["ana"]])
    facts["income"] = [_income("sam", "wages", 9000, verification="unverified")]
    facts["resources"] = [_owned("savings", 90_000, "sam")]
    trace = _decide(facts)
    assert (trace.outcome, _value(trace, "household")) == (P, ["ana"])
    assert (_value(trace, "gross_income"), _value(trace, "monthly_allotment")) == (0, 306)


def test_a_missing_birth_date_is_asked_for_and_never_treated_as_an_age() -> None:
    # Ben has used the three months. Only a child under 14 in the household would lift the
    # limit, and whether Kim is one is not known, so nobody can say that Ben is out.
    ana = _person("ana", work=OUT_OF_MONTHS, pregnant=False)
    kim = _person("kim", birth_date=None, status={"status": "undocumented"})
    trace = _decide(_case(ana, kim), date(2026, 12, 1))
    assert (trace.outcome, _needed(trace)) == (U, [("birth_date", "kim")])
    assert _value(trace, "ineligible_members") is None
    kim["birth_date"] = "2015-01-01"
    trace = _decide(_case(ana, kim), date(2026, 12, 1))
    assert (trace.outcome, _value(trace, "ineligible_members")) == (
        P,
        {"kim": ["SNAP-STATUS-INELIGIBLE"]},
    )
    kim["birth_date"] = "2012-01-01"
    trace = _decide(_case(ana, kim), date(2026, 12, 1))
    assert (trace.outcome, trace.reason_codes()) == (F, ["SNAP-HH-NO-ELIGIBLE-MEMBER"])
    assert _value(trace, "ineligible_members")["ana"] == ["SNAP-ABAWD-TIME-LIMIT"]


# -- who can take part --------------------------------------------------------------------


@pytest.mark.parametrize("kind", list(Ineligibility))
def test_only_reasons_rhode_island_uses_are_ever_given(kind: Ineligibility) -> None:
    unused = {"workfare", "drug_felony", "child_support", "other_program"}
    given_for = {
        "noncitizen": {"status": {"status": "undocumented"}},
        "no_ssn": {"ssn": "refused"},
        "student": {"enrollment": STUDENT, "work": {"unfit": False}},
        "elsewhere": {"takes_part_elsewhere": True},  # 7 CFR 273.3(a) (#182)
    }
    if kind in unused | {"abawd_time_limit"}:  # the time limit has its own test above
        return
    ben = _person("ben", **given_for.get(kind.value, {"disqualifications": [kind.value]}))
    spouse = [{"kind": "spouse", "a": "ana", "b": "ben"}]
    trace = _decide(_case(_person("ana"), ben, relationships=spouse))
    assert (trace.outcome, _value(trace, "snap_household_size")) == (P, 1)
    roles = {"noncitizen": "excluded_prorate", "no_ssn": "excluded_prorate", "student": "nonmember"}
    roles["elsewhere"] = "nonmember"
    assert _value(trace, "member_roles")["ben"] == roles.get(kind.value, "excluded_full")
    assert list(_value(trace, "ineligible_members")) == ["ben"]


def test_the_steps_about_disqualification_read_as_sentences() -> None:
    trace = _decide(_case(_person("ana", disqualifications=["fleeing_felon"])))
    failed = next(n for n in trace.walk() if n.reason_code == "SNAP-DISQ-FLEEING")
    assert failed.label == (
        "Not: fleeing prosecution, custody or confinement, or violating probation or parole"
    )


def test_someone_known_to_be_ineligible_is_not_asked_anything_else() -> None:
    omar = {"id": "omar", "birth_date": "1987-07-07", "status": {"status": "undocumented"}}
    spouse = [{"kind": "spouse", "a": "ana", "b": "omar"}]
    trace = _decide(_case(_person("ana"), omar, relationships=spouse))
    assert (trace.outcome, _needed(trace)) == (P, [])


def test_a_member_whose_status_nobody_has_recorded_is_asked_for_it() -> None:
    trace = _decide(_case(_person("ana", status=None)))
    assert (trace.outcome, _needed(trace)) == (U, [("immigration_status", "ana")])
    # Nothing says they could be disabled, so that is not looked into.
    assert all(n.rule is None or n.rule.id != "snap.disability" for n in trace.walk())


def test_a_status_recorded_as_discrepant_has_to_be_verified_even_for_a_citizen() -> None:
    status = {"status": "us_citizen", "verification": "discrepant"}
    trace = _decide(_case(_person("ana", status=status)))
    assert (trace.outcome, _to_verify(trace)) == (W, [("immigration_status", "ana")])


RESIDENT = {"status": "lawful_permanent_resident", "granted_on": "2024-01-15"} | VERIFIED
NO_DATE = {"status": "lawful_permanent_resident"} | VERIFIED


@pytest.mark.parametrize(
    ("about", "outcome"),
    [
        ({}, U),  # the conditions nobody has asked about could still let them take part
        ({"conditions": {}}, U),  # 40 quarters could too
        ({"conditions": {}, "status": RESIDENT | {"qualifying_quarters": 4}}, F),
        ({"status": RESIDENT | {"qualifying_quarters": 40}}, P),
        ({"status": RESIDENT | {"granted_on": "2021-11-01"}}, P),  # five years on November 1
        ({"status": RESIDENT | {"prior_status": "refugee"}}, P),
        ({"status": RESIDENT | {"prior_status": "parolee"}}, U),
        ({"status": RESIDENT | {"prior_status": "american_indian_born_abroad"}}, P),
        ({"status": RESIDENT | {"military_connection": True}}, P),
        ({"conditions": {"military_connection": True} | VERIFIED}, P),
        ({"conditions": {"earlier_statuses": ["asylee"]} | VERIFIED}, P),
        ({"conditions": {"groups": ["hmong_or_highland_lao"]} | VERIFIED}, P),
        # Time in an earlier qualified status counts toward the five years.
        ({"conditions": {"qualified_since": "2020-06-01"} | VERIFIED}, P),
        ({"status": NO_DATE, "conditions": {"qualified_since": "2020-06-01"} | VERIFIED}, P),
        ({"status": NO_DATE | {"qualifying_quarters": 0}, "conditions": {}}, U),
        (
            {
                "conditions": {"earlier_statuses": ["parolee"], "qualified_since": "2022-06-01"},
                "status": RESIDENT | {"qualifying_quarters": 0},
            },
            F,
        ),
        # Elderly and here lawfully in August 1996 is a condition only if they say so.
        (
            {
                "birth_date": "1930-01-01",
                "conditions": {},
                "status": RESIDENT | {"qualifying_quarters": 0},
            },
            F,
        ),
        ({"birth_date": "2010-01-01"}, P),
        (
            {
                "birth_date": "1930-01-01",
                "conditions": {"lawfully_residing_on_august_22_1996": True} | VERIFIED,
            },
            P,
        ),
    ],
)
def test_a_permanent_resident_is_out_only_once_every_condition_is_answered(
    about: Raw, outcome: Outcome
) -> None:
    trace = _decide(
        _case(
            _person("ana", **{"status": RESIDENT} | about),
            energy_assistance={"received": False} | VERIFIED,
        )
    )
    assert trace.outcome is outcome
    if outcome is F:
        assert _value(trace, "ineligible_members") == {"ana": ["SNAP-LPR-NO-CONDITION"]}


@pytest.mark.parametrize(
    ("about", "waits_for"),
    [
        ({"conditions": {"military_connection": True}}, "military_connection"),
        ({"conditions": {"earlier_statuses": ["asylee"]}}, "earlier_statuses"),
        ({"conditions": {"groups": ["hmong_or_highland_lao"]}}, "exempt_groups"),
        ({"conditions": {"qualified_since": "2020-06-01"}}, "qualified_since"),
        (
            {
                "birth_date": "1930-01-01",
                "conditions": {"lawfully_residing_on_august_22_1996": True},
            },
            "lawfully_residing_on_august_22_1996",
        ),
        # What the status record shows is verified with it, and is enough without the rest.
        (
            {
                "status": RESIDENT | {"prior_status": "refugee"},
                "conditions": {"earlier_statuses": ["asylee"], "groups": ["hmong_or_highland_lao"]},
            },
            None,
        ),
        (
            {
                "status": RESIDENT | {"prior_status": "american_indian_born_abroad"},
                "conditions": {"groups": ["hmong_or_highland_lao"]},
            },
            None,
        ),
        (
            {
                "status": RESIDENT | {"granted_on": "2021-11-01"},
                "conditions": {"qualified_since": "2015-01-01"},
            },
            None,
        ),
        (
            {
                "status": RESIDENT | {"military_connection": True},
                "conditions": {"military_connection": True},
            },
            None,
        ),
        # A "no" that another source contradicts could still turn out to be a yes.
        (
            {
                "status": RESIDENT | {"qualifying_quarters": 0},
                "conditions": {"verification": "discrepant"},
            },
            "military_connection",
        ),
    ],
)
def test_what_makes_a_permanent_resident_eligible_has_to_be_verified(
    about: Raw, waits_for: str | None
) -> None:
    """7 CFR 273.2(f)(1)(ii)(A)."""
    energy = {"energy_assistance": {"received": False}}
    trace = _decide(_case(_person("ana", **{"status": RESIDENT} | about), **energy))
    if waits_for is None:
        assert (trace.outcome, _to_verify(trace)) == (P, [])
    else:
        assert trace.outcome is W
        assert (waits_for, "ana") in _to_verify(trace)
        assert {person for _, person in _to_verify(trace)} == {"ana"}


def test_a_permanent_resident_nobody_has_asked_is_asked_every_condition() -> None:
    trace = _decide(_case(_person("ana", status=RESIDENT)))
    conditions = {"earlier_statuses", "work_quarters", "military_connection", "exempt_groups"}
    assert set(_needed(trace)) == {(fact, "ana") for fact in conditions}


def test_disability_is_asked_about_only_where_it_could_matter() -> None:
    reported = {"findings": [{"determined_by": "self_reported"}]}
    energy = {"energy_assistance": {"received": False} | VERIFIED}
    young = _decide(_case(_person("ana", **reported), **energy))
    assert (young.outcome, _needed(young)) == (U, [("disability_benefit", "ana")])
    # From 60 on, a citizen counts as elderly anyway. (They turn 60 this month.)
    ruth = _person("ruth", birth_date="1966-11-20", **reported)
    assert _decide(_case(ruth, **energy)).outcome is P
    # For a permanent resident it can be the condition that lets them take part.
    resident = ruth | {"status": RESIDENT | {"qualifying_quarters": 0}, "conditions": {}}
    trace = _decide(_case(resident, **energy))
    assert (trace.outcome, _needed(trace)) == (U, [("disability_benefit", "ruth")])
    for benefit, outcome in (("social_security_disability", P), ("none", F)):
        resident["benefits"] = [{"benefit": benefit} | VERIFIED]
        assert _decide(_case(resident, **energy)).outcome is outcome


def test_disability_benefits_show_that_someone_is_unfit_for_work() -> None:
    december = date(2026, 12, 1)
    ana = _person("ana", benefits=[{"benefit": "va_total_disability"} | VERIFIED])
    energy = {"energy_assistance": {"received": False} | VERIFIED}
    assert _decide(_case(ana, **energy), december).outcome is P
    ana["benefits"] = [{"benefit": "none"}]
    asked = _decide(_case(ana, **energy), december)
    assert asked.outcome is U
    assert ("unfit", "ana") in _needed(asked)
    ana["work"] = {"unfit": True} | VERIFIED
    assert _decide(_case(ana, **energy), december).outcome is P


@pytest.mark.parametrize(
    ("work", "waits_for"),
    [
        ({"unfit": True}, "unfit"),
        ({"weekly_hours": 20}, "weekly_work_hours"),
        ({"unpaid_hours": 20}, "unpaid_work_hours"),
        ({"weekly_hours": 12, "program_hours": 8}, "work_program_hours"),
        ({"workfare": True}, "workfare"),
        ({"worked_80_hours_in_30_days": True}, "worked_80_hours_in_30_days"),
    ],
)
def test_what_lifts_the_time_limit_has_to_be_verified_once_it_matters(
    work: Raw, waits_for: str
) -> None:
    """7 CFR 273.2(f)(1)(xiv)(A), 273.24(c)(2)."""
    facts = _case(_person("ana", work=work), circumstances=SERVICE["no"])
    january = date(2027, 1, 1)
    used = {"countable_months": ["2026-09-01", "2026-10-01", "2026-11-01"]}
    waiting = _decide(facts | {"people": [_person("ana", work=work | used)]}, january)
    assert waiting.outcome is W
    assert (waits_for, "ana") in _to_verify(waiting)
    shown = _decide(facts | {"people": [_person("ana", work=work | used | VERIFIED)]}, january)
    assert (shown.outcome, _to_verify(shown)) == (P, [])
    # With months left, they can take part whatever the answer is.
    left = _decide(facts | {"people": [_person("ana", work=work | {"countable_months": []})]})
    assert (left.outcome, _to_verify(left)) == (P, [])


def test_hours_are_verified_where_they_were_recorded() -> None:
    job = {"fact_id": "00000000-0000-4000-8000-000000000001", "verification": "unverified"}
    pay = [_income("ana", "wages", 300, hours_per_week=12, hours_record=job)]
    pay.append(_income("ana", "wages", 200, hours_per_week=8))
    trace = _decide(_case(_person("ana"), income=pay), date(2026, 12, 1))
    assert trace.outcome is W
    assert _value(trace, "facts_to_verify") == [
        {"fact": "weekly_work_hours", "person": "ana", "fact_id": job["fact_id"]}
    ]
    job["verification"] = "verified"
    trace = _decide(_case(_person("ana"), income=pay), date(2026, 12, 1))
    assert (trace.outcome, _to_verify(trace)) == (P, [])


@pytest.mark.parametrize(
    ("paid", "in_program", "to_verify"),
    [
        ({"hours_per_week": 20}, 10, []),  # the verified ones are enough
        ({"hours_per_week": 25, "verification": "unverified"}, 20, ["weekly_work_hours", "income"]),
        ({"hours_per_week": 12}, 20, ["work_program_hours"]),  # these are enough alone
        ({"hours_per_week": 12}, 8, ["work_program_hours"]),  # these are needed as well
    ],
)
def test_only_the_hours_that_are_needed_have_to_be_verified(
    paid: Raw, in_program: int, to_verify: list[str]
) -> None:
    ana = _person("ana", work={"program_hours": in_program})
    trace = _decide(_case(ana, income=[_income("ana", "wages", 400, **paid)]), date(2026, 12, 1))
    assert [fact for fact, _ in _to_verify(trace)] == to_verify
    assert trace.outcome is (W if to_verify else P)


@pytest.mark.parametrize(
    ("work", "jobs", "outcome"),
    [
        (None, [], U),
        (None, [{"hours_per_week": 20}], P),
        (None, [{"hours_per_week": 12}, {"hours_per_week": 8, "type": "self_employment"}], P),
        (None, [{"hours_per_week": 12}, {"hours_per_week": 7}], U),
        (None, [{"hours_per_week": 19}, {}], U),  # the hours of one job are not known
        (None, [{"amount": 942.50}], P),  # 30 hours at $7.25 is 217.50 a week, 942.49 a month
        (None, [{"amount": 940}], U),
        (None, [{"amount": 500}, {"amount": 450, "type": "tips"}], P),
        (None, [{"type": "alimony_received", "amount": 1500}], U),  # not pay for work
        ({"weekly_hours": 20} | VERIFIED, [{"hours_per_week": 5}], P),  # averaged over the month
        ({"weekly_hours": 15, "program_hours": 5} | VERIFIED, [], P),
    ],
)
def test_hours_and_pay_on_record_answer_the_work_rules(
    work: Raw | None, jobs: list[Raw], outcome: Outcome
) -> None:
    income = [_income("ana", "wages", 300, business_expenses=0) | j for j in jobs]
    for i in income:
        if i["type"] != "self_employment":
            del i["business_expenses"]
    facts = _case(_person("ana", work=work), income=income)
    trace = _decide(facts, date(2026, 12, 1))
    assert trace.outcome is outcome


def test_someone_with_no_job_is_asked_whether_they_work_without_pay() -> None:
    """That counts too (7 CFR 273.24(a)(2)(ii), (iii)), and no income shows it."""
    ben = _out(unpaid_hours=None)
    asked = _decide(_couple(**ben), DECEMBER)
    assert (asked.outcome, _needed(asked)) == (U, [("unpaid_work_hours", "ben")])
    ben["work"] |= {"unpaid_hours": 20} | VERIFIED
    assert _value(_decide(_couple(**ben), DECEMBER), "ineligible_members") == {}


def test_pay_is_asked_for_when_what_is_on_record_does_not_give_it() -> None:
    trace = _decide(_case(_person("ana"), income=[_income("ana", "wages", 15, frequency="hourly")]))
    assert (trace.outcome, _needed(trace)) == (U, [("hours_per_week", "ana")])


def test_hours_are_asked_for_when_those_of_one_job_are_not_known() -> None:
    december = date(2026, 12, 1)
    jobs = [_income("ana", "wages", 200, hours_per_week=19), _income("ana", "wages", 200)]
    asked = ("weekly_work_hours", "ana")
    assert asked in _needed(_decide(_case(_person("ana"), income=jobs), december))
    jobs[1]["hours_per_week"] = 0.5
    assert asked not in _needed(_decide(_case(_person("ana"), income=jobs), december))


def test_an_unemployment_benefit_or_claim_excepts_from_the_time_limit() -> None:
    december = date(2026, 12, 1)
    received = _case(_person("ana"), income=[_income("ana", "unemployment", 900)])
    assert _decide(received, december).outcome is P
    claimed = _case(_person("ana", work={"unemployment_claim": True}))
    assert _decide(claimed, december).outcome is P


def test_a_month_of_application_counts_toward_the_time_limit_only_from_its_first_day() -> None:
    for day, full in ((1, True), (2, False)):
        trace = _decide(_case(_person("ana", work={"unfit": False})), date(2026, 11, day))
        counts = next(n for n in trace.walk() if n.label == "Time limit")
        value = next((i.value for i in counts.inputs if i.name == "countable_month"), None)
        assert value is (None if full else False)  # on the 1st it depends on other answers


def _relation(kind: str, a: str, b: str) -> Raw:
    return {"kind": kind, "a": a, "b": b}


def test_children_are_cared_for_by_their_parents_or_else_who_has_parental_control() -> None:
    ana, ruth = _person("ana"), _person("ruth", birth_date="1975-01-01")
    leo = _person("leo", birth_date="2022-06-01", enrollment=None)
    grandmother = _relation("parent", "ruth", "ana")
    control, parent = (
        _relation("parental_control", "ruth", "leo"),
        _relation("parent", "ana", "leo"),
    )

    def caring(*relationships: Raw) -> dict[str, bool]:
        trace = _decide(_case(ana, ruth, leo, relationships=[grandmother, *relationships]))
        members = [n for n in trace.walk() if n.rule and n.rule.id == "snap.member"]
        return {
            next(i.value for i in n.inputs if i.name == "person"): next(
                s.outcome is P for s in n.walk() if s.label == "Caring for a child under 6"
            )
            for n in members
        }

    assert caring(parent, control) == {"ana": True, "ruth": False, "leo": False}
    assert caring(control) == {"ana": False, "ruth": True, "leo": False}


def test_being_in_high_school_is_not_being_in_college() -> None:
    work = {"unfit": False}
    school = {"level": "secondary", "enrollment": "full_time"}
    for level, students in (("secondary", {}), ("post_secondary", {"ana": [STUDENT_CODE]})):
        ana = _person(
            "ana", birth_date="2007-01-01", work=work, enrollment=STUDENT | {"level": level}
        )
        assert _value(_decide(_case(ana, _person("ben"))), "ineligible_members") == students
    # A child's earnings do not count while they are in school, which college is not here.
    kim = _person("kim", birth_date="2010-01-01", enrollment=school)
    family = _case(
        _person("ana"),
        kim,
        relationships=[_relation("parent", "ana", "kim")],
        income=[_income("kim", "wages", 500)],
    )
    assert _value(_decide(family), "gross_income") == 0
    kim["enrollment"] = STUDENT
    assert _value(_decide(family), "gross_income") == 500


@pytest.mark.parametrize(
    ("born", "relationships", "single"),
    [
        ("2018-03-03", [("parent", "ana", "kim")], True),
        (
            "2018-03-03",
            [("parent", "ana", "kim"), ("spouse", "ana", "ben")],
            True,
        ),  # married or not
        ("2018-03-03", [("parent", "ana", "kim"), ("parent", "ben", "kim")], False),
        ("2018-03-03", [("parental_control", "ana", "kim")], True),
        ("2018-03-03", [("parental_control", "ana", "kim"), ("spouse", "ben", "ana")], False),
        ("2018-03-03", [("parental_control", "ana", "kim"), ("parent", "ben", "kim")], False),
        ("2018-03-03", [("parental_control", "ana", "kim"), ("spouse", "ben", "cam")], True),
        # Cam and Dan are on the application but live elsewhere.
        ("2018-03-03", [("parent", "ana", "kim"), ("parent", "dan", "kim")], True),
        ("2018-03-03", [("parental_control", "ana", "kim"), ("spouse", "ana", "dan")], True),
        ("2014-01-01", [("parent", "ana", "kim")], False),  # 12 already
    ],
)
def test_a_single_parent_studying_full_time_needs_no_other_exemption(
    born: str, relationships: list[tuple[str, str, str]], single: bool
) -> None:
    ana = _person("ana", enrollment=STUDENT | {"adequate_child_care": True}, work={"unfit": False})
    kim = _person("kim", birth_date=born, enrollment=None)
    people = [ana, _person("ben"), _person("cam"), kim, _person("dan")]
    here = [["ana", "ben", "cam", "kim"], ["dan"]]
    trace = _decide(
        _case(
            *people,
            relationships=[_relation(*r) for r in relationships],
            living_together=here,
            purchase_and_prepare_together=here,
        )
    )
    assert (trace.outcome, _value(trace, "household")) == (P, here[0])
    students = {} if single else {"ana": [STUDENT_CODE]}
    assert _value(trace, "ineligible_members") == students


def test_being_the_single_parent_of_an_older_child_does_not_exempt() -> None:
    # Ana's twelve-year-old has no other parent here, but the child under 12 does.
    ana = _person("ana", enrollment=STUDENT | {"adequate_child_care": True}, work={"unfit": False})
    kim = _person("kim", birth_date="2018-03-03", enrollment=None)
    tom = _person("tom", birth_date="2014-03-03", enrollment=None)
    related = [_relation("parent", p, "kim") for p in ("ana", "ben")]
    related.append(_relation("parent", "ana", "tom"))
    trace = _decide(_case(ana, _person("ben"), kim, tom, relationships=related))
    assert _value(trace, "ineligible_members") == {"ana": [STUDENT_CODE]}


def test_whether_child_care_is_adequate_is_asked_about_a_child_of_two_parents() -> None:
    ana = _person("ana", enrollment=STUDENT, work={"unfit": False})
    kim = _person("kim", birth_date="2018-03-03", enrollment=None)
    parents = [_relation("parent", p, "kim") for p in ("ana", "ben")]
    asked = _decide(_case(ana, _person("ben"), kim, relationships=parents))
    assert (asked.outcome, _needed(asked)) == (U, [("adequate_child_care", "ana")])


COVERED = {"ri_works": {"covered": True}}


def test_numbers_are_deemed_given_only_when_everyone_receives_ssi_or_ri_works() -> None:
    energy = {"energy_assistance": {"received": False} | VERIFIED}
    spouse = {"relationships": [{"kind": "spouse", "a": "ana", "b": "ben"}]}
    people = [_person("ana", ssn=None), _person("ben", ssn=None, **COVERED)]
    ssi, tanf = _income("ana", "ssi", 900), _income("ben", "tanf", 300)
    both = _decide(_case(*people, income=[ssi, tanf], **spouse, **energy))
    assert (both.outcome, _needed(both)) == (P, [])
    # The grant is paid to Ben. Whom it covers is another matter.
    unsaid = [people[0], people[1] | {"ri_works": None}]
    asked = _decide(_case(*unsaid, income=[ssi, tanf], **spouse, **energy))
    assert (asked.outcome, _needed(asked)) == (U, [("ssn", "ana"), ("ssn", "ben")])
    people[1]["ri_works"] = None
    one = _decide(_case(*people, income=[ssi], **spouse, **energy))
    assert (one.outcome, _needed(one)) == (U, [("ssn", "ana"), ("ssn", "ben")])
    people[0]["ssn"], people[1]["ri_works"] = "refused", {"covered": True}
    refused = _decide(_case(*people, income=[ssi, tanf], **spouse, **energy))
    assert _value(refused, "ineligible_members") == {"ana": ["SNAP-SSN-REFUSED"]}


# -- limits and categorical eligibility ---------------------------------------------------

SERVICE: dict[str, Raw] = {
    "unknown": {"farmworker": False},
    "no": {"farmworker": False, "tanf_funded_service": False},
    "yes": {"farmworker": False, "tanf_funded_service": True},
}


@pytest.mark.parametrize(
    ("wages", "savings", "outcome"),
    [
        (1000, 500, P),
        (1800, 500, P),  # over 130%, within 185%
        (1000, 9000, P),  # no limit on resources
        (2462, 500, F),  # over 185%
    ],
)
def test_every_household_has_a_tanf_funded_service_and_nobody_is_asked(
    wages: int, savings: int, outcome: Outcome
) -> None:
    """RICR 1.5.1(A)(7), (H)(1)(a): who may have DHS's information publication goes by income
    alone, and USDA's chart says "All households are eligible (publication)" (C19). Whatever was
    said about it changes nothing, and its own limit of 185% still applies."""
    facts = _case(
        _person("ana"),
        income=[_income("ana", "wages", wages)],
        expenses=[_rent(800), _rent(90, type="heating_cooling", **VERIFIED)],
        resources=[_owned("savings", savings)],
    )
    for answer in SERVICE:
        trace = _decide(facts | {"circumstances": SERVICE[answer]})
        assert (trace.outcome, _needed(trace)) == (outcome, []), answer


@pytest.mark.parametrize(
    ("who", "kinds", "helps"),
    [
        ("ana", ["intentional_program_violation"], False),
        ("ben", ["intentional_program_violation"], False),
        ("ben", ["fleeing_felon"], False),
        ("ben", ["felony_not_in_compliance"], False),
        ("ana", ["work_requirement"], False),  # the head of household
        ("ben", ["work_requirement"], True),
        ("ben", ["work_requirement", "fleeing_felon"], False),  # whichever comes first
    ],
)
def test_which_disqualifications_end_categorical_eligibility(
    who: str, kinds: list[str], helps: bool
) -> None:
    """7 CFR 273.2(j)(2)(vii)(A), (C), (D). RICR 1.5.1(G) leaves out the felonies."""
    people = [_person(p, disqualifications=kinds if p == who else []) for p in ("ana", "ben")]
    facts = _case(
        *people,
        relationships=[{"kind": "spouse", "a": "ana", "b": "ben"}],
        income=[_income("ana", "wages", 2000)],
        expenses=[_rent(1500)],
    )
    # The TANF-funded service every household has (C19), unless one of these ends it.
    for answer in SERVICE:
        trace = _decide(facts | {"circumstances": SERVICE[answer]})
        assert (trace.outcome, _needed(trace)) == (P if helps else F, [])
    # Nor can everyone receiving RI Works make it eligible, or make it worth asking about. With the
    # grant they are over 185% for one (2,600 against 2,461), where the service can't help.
    facts |= {"income": [*facts["income"], _income("ana", "tanf", 600)]}
    trace = _decide(facts)  # someone out over a work requirement need not receive it (1.5.1(J))
    assert (trace.outcome, _needed(trace)) == (
        (U, [("receives_tanf", "ana")]) if helps else (F, [])
    )
    facts["people"] = [p | COVERED for p in people]
    assert _decide(facts).outcome is (P if helps else F)


def test_a_household_where_those_taking_part_receive_assistance_has_no_limits() -> None:
    omar = {"id": "omar", "birth_date": "1987-07-07", "status": {"status": "undocumented"}}
    facts = _case(
        _person("ana", **COVERED),
        omar,
        relationships=[{"kind": "spouse", "a": "ana", "b": "omar"}],
        income=[_income("ana", "tanf", 300), _income("omar", "wages", 5000)],
        expenses=[_rent(1500)],
        resources=[_owned("savings", 9000, "omar", verification="unverified")],
    )
    # Half of Omar's pay counts: 300 + 2,500 is over 185% for one (2,461), where the TANF-funded
    # service every household has can't help (C19).
    trace = _decide(facts)
    assert (trace.outcome, _value(trace, "gross_income")) == (P, 2800)
    assert _to_verify(trace) == []  # what they own does not matter
    # A grant that is suspended or too small to be paid still counts as received. Without an
    # answer, a grant of nothing does not.
    facts["income"][0]["amount"] = 0
    assert _decide(facts).outcome is P
    del facts["people"][0]["ri_works"]
    assert _decide(facts).reason_codes()[0] == "SNAP-GROSS-OVER"


WORKS = {"work": {"weekly_hours": 30} | VERIFIED}


@pytest.mark.parametrize(
    ("ben", "eligible"),
    [
        (WORKS, False),
        (WORKS | {"ri_works": {"covered": True}}, True),
        ({"status": {"status": "undocumented"}}, True),
        ({"disqualifications": ["work_requirement"]}, True),
        ({"enrollment": STUDENT, "work": {"unfit": False, "weekly_hours": 0}}, True),
        # FNS Handbook 310 section 846 leaves out someone who won't give a number too (C17).
        ({"ssn": "refused"}, True),
        # These are still members whose income and savings count, and they receive nothing.
        ({"work": OUT_OF_MONTHS, "pregnant": False}, False),
        ({"disqualifications": ["intentional_program_violation"]}, False),
    ],
)
def test_everyone_who_counts_has_to_receive_assistance_for_the_limits_to_fall_away(
    ben: Raw, eligible: bool
) -> None:
    """7 CFR 273.2(j)(2)(ix); 218-RICR-20-00-1 section 1.5.1(J)(1)."""
    facts = _case(
        _person("ana"),
        _person("ben", **ben),
        relationships=[_relation("spouse", "ana", "ben")],
        income=_over_the_service(),
        resources=[_owned("savings", 9000, "ben")],
        energy_assistance={"received": False},
    )
    trace = _decide(facts, date(2026, 12, 1))
    assert trace.outcome is (P if eligible else F), _needed(trace)
    over = ["SNAP-RESOURCES-OVER", "SNAP-NET-OVER"]
    assert trace.reason_codes() == ([] if eligible else over)


def test_an_assistance_household_is_not_asked_about_another_way_to_be_eligible() -> None:
    ids = ("ana", "ben", "kim")
    facts = _case(
        *(_person(p, **COVERED) for p in ids),
        relationships=[_relation("spouse", "ana", "ben"), _relation("parent", "ana", "kim")],
        income=[_income("ana", "tanf", 30), _income("ana", "wages", 4100)],
        circumstances=SERVICE["unknown"],
    )
    trace = _decide(facts)  # no limit applies, but the benefit comes to nothing
    assert (trace.outcome, _needed(trace)) == (F, [])
    assert all(n.label != "Through a TANF-funded service" for n in trace.walk())


def test_a_disabled_member_is_treated_as_an_elderly_one() -> None:
    energy = {"energy_assistance": {"received": False} | VERIFIED}
    facts = _case(
        _person("ana"),
        income=[_income("ana", "social_security", 1300)],
        expenses=[_rent(135, type="medical", for_person="ana", **VERIFIED)],
        resources=[_owned("other_real_property", 4000)],
        **energy,
    )
    people = {
        "neither": _person("ana", benefits=[{"benefit": "none"}]),
        "elderly": _person("ana", birth_date="1966-11-30"),  # 60 this month
        "disabled": _person("ana", benefits=[{"benefit": "social_security_disability"} | VERIFIED]),
    }
    asked, nets = {}, {}
    for name, ana in people.items():
        trace = _decide(_beyond_reach(facts | {"people": [ana]}))
        asked[name], nets[name] = _needed(trace), _value(trace, "net_income")
    # With Zed the limits apply (``_beyond_reach``). The resource limit is $4,750 instead of
    # $3,000, and medical costs over $35 bring the standard medical deduction: 1,300 - 217 - 183
    # = 900.
    assert asked == {"neither": [("resource_use", None)], "elderly": [], "disabled": []}
    assert nets == {"neither": None, "elderly": 900, "disabled": 900}


@pytest.mark.parametrize(
    ("kind", "born", "asked"),
    [
        ("social_security", "1990-05-01", True),
        ("veterans_benefits", "1990-05-01", True),
        ("pension", "1990-05-01", True),
        ("unemployment", "1990-05-01", False),
        ("retirement_distribution", "1990-05-01", False),
        ("social_security", "2008-11-02", True),  # 18 that day
        ("social_security", "2008-11-03", False),  # a child's, whoever it is for
        ("social_security", "1966-12-01", True),  # 59
        ("social_security", "1966-11-30", False),  # counts as 60, so it changes nothing
    ],
)
def test_whether_an_income_is_for_a_disability_is_asked_where_it_could_be(
    kind: str, born: str, asked: bool
) -> None:
    """218-RICR-20-00-1 section 1.4.11(A). The form asks only whether someone has a disability."""
    ben = _person("ben", birth_date=born)
    paid = _income("ben", kind, 300, fact_id="00000000-0000-4000-8000-000000000001")
    facts = _case(
        _person("ana", birth_date="1970-05-01"),
        ben,
        relationships=[_relation("parent", "ana", "ben")] if born > "2000" else [],
        income=[paid],
        energy_assistance={"received": False},
    )
    trace = _decide(facts)
    if not asked:
        assert (trace.outcome, _needed(trace)) == (P, [])
        return
    assert trace.outcome is U
    question = {"fact": "disability_benefit", "person": "ben", "fact_id": paid["fact_id"]}
    assert _value(trace, "facts_needed") == [question]
    ben["benefits"] = [{"benefit": "none"}]
    assert _decide(facts).outcome is P


@pytest.mark.parametrize(
    ("about", "matters"),
    [
        ({}, True),
        ({"disqualifications": ["intentional_program_violation"]}, True),  # deductions go on
        ({"status": {"status": "undocumented"}}, False),
        ({"ssn": "refused"}, False),
        ({"ssn": "refused", "enrollment": STUDENT, "work": {"unfit": False}}, False),
        # It could be what makes them eligible, so it is asked after all.
        ({"status": RESIDENT | {"qualifying_quarters": 0}, "conditions": {}}, True),
    ],
)
def test_a_disability_is_settled_only_for_someone_it_matters_for(about: Raw, matters: bool) -> None:
    ben = _person("ben", findings=[{"determined_by": "self_reported"}], **about)
    facts = _case(
        _person("ana"),
        ben,
        relationships=[_relation("spouse", "ana", "ben")],
        income=[_income("ana", "wages", 1600)],
        expenses=[_rent(1800)],  # over the cap that does not apply with a disabled member
        circumstances=SERVICE["yes"],
        energy_assistance={"received": False},
    )
    trace = _decide(facts)
    assert _needed(trace) == ([("disability_benefit", "ben")] if matters else [])
    assert trace.outcome is (U if matters else P)
    beside = {n.label for n in trace.walk() if "changes nothing while they do not" in n.label}
    assert beside == (
        set() if matters else {"ben: disability, which changes nothing while they do not take part"}
    )
    # Nor does it have to be verified.
    ben["benefits"] = [{"benefit": "railroad_disability"}]
    trace = _decide(facts)
    assert _to_verify(trace) == ([("disability_benefit", "ben")] if matters else [])


@pytest.mark.parametrize(
    ("about", "reason"),
    [
        ({"enrollment": STUDENT, "work": {"unfit": False, "weekly_hours": 0}}, STUDENT_CODE),
        ({"work": OUT_OF_MONTHS, "pregnant": False}, "SNAP-ABAWD-TIME-LIMIT"),
    ],
)
def test_nobody_is_left_out_before_it_is_settled_whether_they_are_disabled(
    about: Raw, reason: str
) -> None:
    """A disability benefit shows that they are unfit for work (7 CFR 273.24(c)(2)(i)), whatever
    was answered about that."""
    ben = _person("ben", findings=[{"determined_by": "self_reported"}], **about)
    facts = _case(ben, energy_assistance={"received": False})
    december = date(2026, 12, 1)
    asked = _decide(facts, december)
    assert asked.outcome is U  # not denied because nobody can take part
    assert ("disability_benefit", "ben") in _needed(asked)
    ben["benefits"] = [{"benefit": "none"}]
    denied = _decide(facts, december)
    assert (denied.outcome, _needed(denied)) == (F, [])
    assert _value(denied, "ineligible_members") == {"ben": [reason]}
    ben["benefits"] = [{"benefit": "social_security_disability"} | VERIFIED]
    assert _decide(facts, december).outcome is P


def test_an_ineligible_member_with_only_excluded_income_has_none_of_their_own() -> None:
    omar = {"id": "omar", "birth_date": "1987-07-07", "status": {"status": "undocumented"}}
    facts = _case(
        _person("ana"),
        omar,
        relationships=[_relation("spouse", "ana", "omar")],
        income=[_income("ana", "wages", 1000)],
        expenses=[_rent(500, "omar")],
    )
    nets = {}
    for kind in ("in_kind", "pension"):
        theirs = _income("omar", kind, 2)
        nets[kind] = _value(_decide(facts | {"income": [*facts["income"], theirs]}), "net_income")
    # 1,000 - 200 - 217 = 583 and half is 291.50. All of the rent is 208.50 over that, rounded to
    # 209. Once Omar has an income of his own, half of it and of the rent count: 584, and 250 is
    # not over half of that.
    assert nets == {"in_kind": 374, "pension": 584}


def test_resources_hold_the_decision_only_when_they_could_change_it() -> None:
    land = _owned("other_real_property", 9000, verification="unverified")
    ana = _person("ana")
    every_household = _case(ana, resources=[land])  # has the TANF-funded service (C19)
    within = _beyond_reach(every_household)
    assert _needed(_decide(within)) == [("resource_use", None)]
    over_income = within | {"income": [_income("ana", "wages", 4000)]}
    trace = _decide(over_income)
    assert trace.outcome is F
    assert trace.reason_codes() == ["SNAP-GROSS-OVER", "SNAP-NET-OVER"]
    service = _decide(every_household)
    assert (service.outcome, _needed(service), _to_verify(service)) == (P, [], [])
    shown = next(n for n in service.walk() if n.label == "Resources, which do not decide it")
    assert shown.find("liquid_resources") is not None
    # Over the limit only on their word: to be verified, not denied.
    savings = within | {"resources": [_owned("savings", 9000, verification="unverified")]}
    held = _decide(savings)
    assert (held.outcome, _to_verify(held)) == (W, [("resource", None)])
    assert _steps(held)[-2:] == ["Benefit and certification", "Expedited service"]
    # Once it is proved, a denial gives every limit the household is over.
    over_both = over_income | {"resources": [_owned("savings", 9000)]}
    assert _decide(over_both).reason_codes() == [
        "SNAP-GROSS-OVER",
        "SNAP-RESOURCES-OVER",
        "SNAP-NET-OVER",
    ]


# -- certification, expedited service and what is shown ------------------------------------


def test_farm_work_is_asked_about_where_it_changes_the_period() -> None:
    ana = _person("ana")
    asked = _decide(_case(ana, circumstances={}))
    assert (asked.outcome, _needed(asked)) == (U, [("migrant_or_seasonal_farmworker", None)])
    farm = _case(ana, circumstances={"farmworker": True}, income=[_income("ana", "wages", 1000)])
    trace = _decide(farm)
    assert (trace.outcome, _value(trace, "certification_type")) == (P, "migrant")
    # Whether they are destitute matters for expedited service only, so it waits for an answer
    # without holding up the decision.
    assert _needed(trace) == [("destitute_migrant", None)]
    assert "expedited" not in {i.name for i in trace.inputs}
    for destitute in (True, False):
        farm["circumstances"]["destitute"] = destitute
        assert _value(_decide(farm), "expedited") is destitute
    # An elderly household is certified for 36 months either way.
    ruth = _person("ruth", birth_date="1950-01-01")
    energy = {"energy_assistance": {"received": False} | VERIFIED}
    assert _decide(_case(ruth, circumstances={}, **energy)).outcome is P


def test_expedited_service_rests_on_what_was_reported_not_on_proof() -> None:
    ana = _person("ana", ssn=None)
    cash = _owned("cash", 100, verification="unverified")
    trace = _decide(_case(ana, resources=[cash], income=[_income("ana", "wages", 149)]))
    assert (trace.outcome, _value(trace, "expedited")) == (U, True)
    assert _value(trace, "benefits_due_by") == date(2026, 11, 9)
    cash["value"] = 101
    assert _value(_decide(_case(ana, resources=[cash])), "expedited") is False
    denied = _decide(_case(_person("ana"), income=[_income("ana", "wages", 9000)]))
    assert (denied.outcome, _value(denied, "expedited")) == (F, None)


def test_a_homeless_household_gets_the_homeless_shelter_deduction_if_it_pays_anything() -> None:
    wages = [_income("ana", "wages", 1000)]
    nets = {}
    for place in ("homeless", "shelter", "private_residence"):
        ana = _person("ana", living_arrangement=place)
        nets[place] = _value(_decide(_case(ana, income=wages, expenses=[_rent(10)])), "net_income")
    # 1,000 - 200 - 217 = 583. The homeless shelter deduction comes off that: 583 - 206 = 377.
    # Half of 583 would swallow 205.66 as a shelter cost (C1, #152).
    assert nets == {"homeless": 377, "shelter": 377, "private_residence": 583}
    less = [_income("ana", "wages", 400)]
    ana = _person("ana", living_arrangement="homeless")
    trace = _decide(_case(ana, income=less, expenses=[_rent(10)]))
    assert _value(trace, "net_income") == 0  # 400 - 80 - 217 = 103; 206 covers it
    housed = _decide(_case(_person("ana"), income=less, expenses=[_rent(10)]))
    assert _value(housed, "net_income") == 103


def test_whether_they_are_homeless_is_asked_when_no_address_is_on_record() -> None:
    at_home = {"arrangement": "none", "place": "home"}  # it isn't an institution
    ana = _person("ana", living_arrangement=None, living=at_home)
    less = [_income("ana", "wages", 400)]
    facts = _case(ana, income=less, expenses=[_rent(10)])
    asked = _decide(facts)
    assert (asked.outcome, _needed(asked)) == (U, [("homeless", None)])
    assert _value(asked, "monthly_allotment") is None
    for where, net in (("homeless", 0), ("private_residence", 103)):
        ana["living_arrangement"] = where
        trace = _decide(facts)
        assert (trace.outcome, _value(trace, "net_income")) == (P, net)
    ana["living_arrangement"], facts["expenses"] = None, []
    assert _decide(facts).outcome is P  # with nothing to pay it makes no difference


def test_a_short_stay_in_a_hospital_does_not_hide_that_they_are_homeless() -> None:
    at_home = {"arrangement": "none", "place": "home"}
    ana = _person("ana", living_arrangement="homeless", stay="other", living=at_home)
    facts = _case(ana, income=[_income("ana", "wages", 400)], expenses=[_rent(10)])
    assert _value(_decide(facts), "net_income") == 0


def test_figures_that_rest_on_missing_facts_are_not_given() -> None:
    ana = _person("ana", ssn=None)
    trace = _decide(_case(ana, income=[_income("ana", "wages", 1000, verification="unverified")]))
    shown = {i.name.partition("[")[0] for i in trace.inputs}
    assert trace.outcome is U
    assert shown == {"household", "expedited", "facts_needed", "facts_to_verify"}
    ana["ssn"] = "applied"
    provisional = _decide(
        _case(ana, income=[_income("ana", "wages", 1000, verification="unverified")])
    )
    assert provisional.outcome is W
    assert _value(provisional, "monthly_allotment") == 131
    assert provisional.reason_codes() == []
    assert _value(provisional, "interim_report_month") is not None
    assert "report_income_over" in {i.name for i in provisional.inputs}
    denied = _decide(_case(ana, income=[_income("ana", "wages", 9000)]))
    assert denied.outcome is F
    assert _value(denied, "gross_income") == 9000
    for name in ("monthly_allotment", "certification_end", "expedited"):
        assert _value(denied, name) is None


def test_the_nested_rules_never_wait_for_proof_the_decision_already_waits_for() -> None:
    income = [_income("ana", "wages", 1000, verification="unverified")]
    trace = _decide(_case(_person("ana"), income=income))
    step = next(n for n in trace.walk() if n.label == "Benefit and certification")
    assert (step.outcome, step.detail) == (W, "rests on facts still to be verified")
    assert {c.outcome for c in step.children} == {P}
    # Income is never left out, so there is no second way to look at it.
    assert all(n.label != "Without what is not verified" for n in trace.walk())


def test_what_is_missing_and_what_is_not_verified_are_both_listed() -> None:
    heat = _rent(90, type="heating_cooling")
    trace = _decide(
        _case(_person("ana", ssn=None), income=[_income("ana", "wages", 1000)], expenses=[heat])
    )
    assert (trace.outcome, _needed(trace)) == (U, [("ssn", "ana")])
    assert _to_verify(trace) == [("expense", "ana")]


# -- deciding without what is not verified --------------------------------------------------

DECEMBER = date(2026, 12, 1)  # the first month that three used months can leave someone out of
OUT = {"pregnant": False, "work": OUT_OF_MONTHS | {"weekly_hours": 0}}  # every answer is a no


def _out(**work: Any) -> Raw:
    return OUT | {"work": OUT["work"] | work}


def _couple(**ben: Any) -> Raw:
    """Ana works. Whether Ben can take part turns on what is given."""
    return _case(
        _person("ana"),
        _person("ben", **ben),
        relationships=[_relation("spouse", "ana", "ben")],
        income=[_income("ana", "wages", 1000, hours_per_week=30)],
        circumstances=SERVICE["no"],
        energy_assistance={"received": False},
    )


def _both_ways(facts: Raw, applied: date = DECEMBER) -> tuple[Criterion, Criterion]:
    """Decided when everything is verified, and without what is not."""
    waits = _decide(facts, applied)
    return waits, _decide(facts | {"leave_out_unverified": True}, applied)


@pytest.mark.parametrize(
    "ben",
    [
        _out(unfit=True),
        _out(weekly_hours=25),
        _out(worked_80_hours_in_30_days=True),
        _out(verification="discrepant"),  # another source says otherwise, so it waits too
        WORKS
        | {
            "status": RESIDENT | {"qualifying_quarters": 0},
            "conditions": {"military_connection": True},
        },
        # Without a status nothing else about them matters, so nothing more is asked.
        {"status": {"status": "cofa_migrant"}, "ssn": None, "disqualifications": None},
        {"benefits": [{"benefit": "railroad_disability"}]} | OUT,
        WORKS | {"ssn": "applied", "ssn_record": UNVERIFIED},
        WORKS | {"ssn": "good_cause", "ssn_record": UNVERIFIED},
    ],
)
def test_someone_is_left_out_when_only_proof_could_let_them_take_part(ben: Raw) -> None:
    waits, goes_on = _both_ways(_couple(**ben))
    assert waits.outcome is (W if ben.get("ssn", "provided") else U)
    assert (goes_on.outcome, _needed(goes_on)) == (P, [])
    assert _value(goes_on, "ineligible_members") == {"ben": ["SNAP-NOT-VERIFIED"]}
    assert _value(goes_on, "member_roles") == {"ana": "member", "ben": "excluded_prorate"}
    # 1,000 - 200 - 217 = 583; 306 - 175, and 562 - 175 for two.
    assert _value(goes_on, "monthly_allotment") == 131
    assert _value(waits, "monthly_allotment_without_unverified") == 131
    if waits.outcome is W:
        assert _value(waits, "monthly_allotment") == 387
        assert _value(goes_on, "monthly_allotment_if_verified") == 387
    assert _to_verify(goes_on) == _to_verify(waits) != []
    assert {name.partition("[")[0] for name in (i.name for i in goes_on.inputs)} <= RESULTS


# What a result can have at the top.
RESULTS = {
    *("household", "member_roles", "snap_household_size", "ineligible_members", "members_until"),
    *("gross_income", "net_income", "monthly_allotment", "initial_month_allotment"),
    *("issued_with_next_month", "certification_type", "reporting", "certification_months"),
    *("certification_start", "certification_end", "interim_report_month", "report_income_over"),
    *("monthly_allotment_if_verified", "monthly_allotment_without_unverified"),
    *("expedited", "benefits_due_by", "facts_needed", "facts_to_verify", "household_choices"),
    "facts_without_effect",
}


@pytest.mark.parametrize(
    ("ben", "unanswered"),
    [
        (_out(unfit=True) | {"pregnant": None}, ["pregnant"]),
        (_out(unfit=True, countable_months=None), ["countable_months_used"]),
        (_out(weekly_hours=25, program_hours=None), ["work_program_hours"]),
        (_out(weekly_hours=25, unpaid_hours=None), ["unpaid_work_hours"]),
        (_out(weekly_hours=25, workfare=None), ["workfare"]),
        (
            WORKS | {"status": RESIDENT, "conditions": {"military_connection": True}},
            ["work_quarters"],
        ),
        (
            OUT | {"pregnant": None, "benefits": [{"benefit": "railroad_disability"}]},
            ["pregnant"],
        ),
        (_out(unfit=None) | {"benefits": [{"benefit": "railroad_disability"}]}, ["unfit"]),
        # Another benefit could show the disability.
        (OUT | {"findings": [{"determined_by": "ssa"}]}, ["disability_benefit"]),
    ],
)
def test_nobody_is_left_out_while_an_open_question_could_let_them_take_part(
    ben: Raw, unanswered: list[str]
) -> None:
    """An answer nobody has given is never taken for a "no", whatever is left out."""
    waits, goes_on = _both_ways(_couple(**ben))
    assert (waits.outcome, _needed(waits)) == (W, [])  # with proof, nothing more matters
    assert "monthly_allotment_without_unverified" not in {i.name for i in waits.inputs}
    assert (goes_on.outcome, _needed(goes_on)) == (U, [(fact, "ben") for fact in unanswered])
    assert _to_verify(goes_on) == _to_verify(waits) != []
    assert _value(goes_on, "monthly_allotment_if_verified") == 387


def test_a_contradicted_no_is_asked_about_together_with_what_is_still_open() -> None:
    """It can still turn out to be a yes, but another answer could be enough without it."""
    doubtful = _out(countable_months=None, verification="discrepant")
    waits, goes_on = _both_ways(_couple(**doubtful))
    for trace in (waits, goes_on):
        assert (trace.outcome, _needed(trace)) == (U, [("countable_months_used", "ben")])
        assert ("unfit", "ben") in _to_verify(trace)


def test_someone_barred_for_another_reason_is_not_left_out_for_want_of_proof() -> None:
    ben = {
        "disqualifications": ["intentional_program_violation"],
        "status": {"status": "cofa_migrant"},
    }
    facts = _couple(**ben) | {"expenses": [_rent(90, type="heating_cooling")]}
    waits, goes_on = _both_ways(facts)
    assert (waits.outcome, goes_on.outcome) == (W, P)
    for trace in (waits, goes_on):
        assert _to_verify(trace) == [("expense", "ana")]
        assert _value(trace, "ineligible_members") == {"ben": ["SNAP-DISQ-IPV"]}
        assert _value(trace, "member_roles")["ben"] == "excluded_full"


@pytest.mark.parametrize(
    ("bill", "benefit", "allotment"),
    [
        ("verified", "verified", 291),  # 1,400 - 217 - 183 = 1,000; 1,450 - 500; 306 - 15
        ("unverified", "verified", 208),  # 1,183; 1,450 - 591.50 = 858.50; 324; 306 - 98
        ("verified", "unverified", 181),  # 1,183; at most 769; 414; 306 - 125
        ("unverified", "unverified", 181),
    ],
)
def test_a_disability_counts_once_it_is_verified_whatever_else_is_not(
    bill: str, benefit: str, allotment: int
) -> None:
    """It brings medical costs, and shelter costs over the limit (7 CFR 273.9(d)(3), (6)(ii))."""
    ana = _person(
        "ana", benefits=[{"benefit": "social_security_disability", "verification": benefit}]
    )
    facts = _case(
        ana,
        income=[_income("ana", "social_security", 1400)],
        expenses=[_rent(1450), _rent(135, type="medical", verification=bill)],
        energy_assistance={"received": False},
        circumstances=SERVICE["no"],
    )
    waits, goes_on = _both_ways(facts, date(2026, 11, 2))
    assert (_value(goes_on, "monthly_allotment"), goes_on.outcome) == (allotment, P)
    assert _value(waits, "monthly_allotment") == 291
    unproved = {("expense", "ana"): bill, ("disability_benefit", "ana"): benefit}
    to_verify = {fact for fact, status in unproved.items() if status == "unverified"}
    assert set(_to_verify(goes_on)) == set(_to_verify(waits)) == to_verify


RUTH = {"birth_date": "1956-01-15"}  # 70
NOVEMBER = date(2026, 11, 2)
HEAT = _rent(90, type="heating_cooling")


def _bills(*people: Raw, expenses: list[Raw], **kw: Any) -> Raw:
    """Decided on everything but what the bills bring."""
    answered: Raw = {"circumstances": SERVICE["no"], "energy_assistance": {"received": False}}
    pension = [_income("ana", "social_security", 1400)]
    return _case(*people, expenses=expenses, **({"income": pension} | answered | kw))


@pytest.mark.parametrize(
    ("people", "income", "outcome"),
    [
        ([_person("ana", **RUTH)], [], P),
        ([_person("ana", **RUTH), _person("ben", birth_date="2012-01-01")], [], P),
        # Someone of 36 lives with them, or someone earns.
        ([_person("ana", **RUTH), _person("ben", **WORKS)], [], W),
        ([_person("ana", **RUTH)], [_income("ana", "wages", 100)], W),
    ],
)
def test_an_elderly_household_without_earnings_is_believed_about_its_heating_bill(
    people: list[Raw], income: list[Raw], outcome: Outcome
) -> None:
    """The Elderly Simplified Application Project (RICR 1.24.2(A), 1.24.5(B)(1))."""
    facts = _bills(*people, expenses=[_rent(700), HEAT])
    trace = _decide(facts | {"income": facts["income"] + income})
    assert (trace.outcome, _to_verify(trace)) == (
        (P, []) if outcome is P else (W, [("expense", "ana")])
    )
    if outcome is P:
        assert _value(trace, "certification_type") == "esap"


def test_who_is_believed_about_heat_is_also_believed_that_electricity_runs_it() -> None:
    facts = _bills(_person("ana", **RUTH), expenses=[_rent(700), _rent(80, type="electric")])
    said: Raw = {"heating_or_cooling": {"billed": True}}
    trace = _decide(facts | said)
    assert (trace.outcome, _to_verify(trace)) == (P, [])
    said["heating_or_cooling"] |= {"verification": "discrepant"}
    assert _to_verify(_decide(facts | said)) == [("heating_or_cooling_billed", None)]


@pytest.mark.parametrize(
    ("bills", "fact"),
    [
        ([HEAT], ("expense", "ana")),
        ([_rent(80, type="electric")], ("heating_or_cooling_billed", None)),
    ],
)
def test_without_a_disability_that_is_not_shown_their_bills_have_to_be_shown_too(
    bills: list[Raw], fact: tuple[str, str | None]
) -> None:
    """With it they are in the Elderly Simplified Application Project, and without it not. The
    bill is then left out as well, so they are told that it needs proof."""
    ana = _person("ana", benefits=[{"benefit": "railroad_disability"}])
    facts = _bills(ana, expenses=[_rent(700), *bills], heating_or_cooling={"billed": True})
    waits, goes_on = _both_ways(facts, NOVEMBER)
    disability = ("disability_benefit", "ana")
    assert (waits.outcome, _to_verify(waits)) == (W, [disability])
    assert (goes_on.outcome, _to_verify(goes_on)) == (P, [disability, fact])
    assert _value(waits, "certification_type") == "esap"
    assert _value(goes_on, "certification_type") == "simplified"
    # Once the disability is shown, their word is enough again.
    ana["benefits"][0] |= VERIFIED
    assert _decide(facts).outcome is P


@pytest.mark.parametrize(
    "said",
    [
        _out(unfit=True) | {"findings": [{"determined_by": "self_reported"}]},
        _out(unfit=True) | {"findings": [{"determined_by": "ssa"}]},
        OUT | {"findings": [{"determined_by": "ssa", "verification": "discrepant"}]},
        OUT | {"findings": [{"determined_by": "veterans_affairs", "va_rating_percent": 100}]},
    ],
)
def test_a_disability_is_left_out_only_once_they_were_asked_which_benefits_they_receive(
    said: Raw,
) -> None:
    facts = _couple(**said) | {"leave_out_unverified": True}
    ben = facts["people"][1]
    asked = _decide(facts, DECEMBER)
    assert (asked.outcome, _needed(asked)) == (U, [("disability_benefit", "ben")])
    ben["benefits"] = [{"benefit": "none"}]
    left_out = _decide(facts, DECEMBER)
    assert (left_out.outcome, _needed(left_out)) == (P, [])
    assert _value(left_out, "ineligible_members") == {"ben": ["SNAP-NOT-VERIFIED"]}
    ben["benefits"] = [{"benefit": "social_security_disability"} | VERIFIED]
    shown = _decide(facts, DECEMBER)
    assert (shown.outcome, _value(shown, "ineligible_members")) == (P, {})


def test_a_disability_that_changes_nothing_is_neither_proved_nor_asked_about() -> None:
    november = date(2026, 11, 2)
    facts = _case(
        _person("ana", findings=[{"determined_by": "ssa"}]),
        income=[_income("ana", "wages", 1600)],
        circumstances=SERVICE["no"],
        energy_assistance={"received": False},
    )
    for trace in _both_ways(facts, november):
        assert (trace.outcome, _needed(trace), _to_verify(trace)) == (P, [], [])
    # With it, shelter costs count without a limit.
    waits, goes_on = _both_ways(facts | {"expenses": [_rent(1800)]}, november)
    for trace in (waits, goes_on):
        assert _to_verify(trace) == [("disability_finding", "ana")]
    identity = ("identity", "ana")  # with that, they would not have to wait for the rest
    assert (waits.outcome, _needed(waits)) == (W, [identity])
    assert (goes_on.outcome, _needed(goes_on)) == (U, [identity, ("disability_benefit", "ana")])


def test_nobody_is_asked_which_benefits_they_receive_when_it_is_ssi() -> None:
    """It is an income, which has to be verified whatever is left out."""
    facts = _couple(**OUT)
    facts["income"].append(_income("ben", "ssi", 500, verification="unverified"))
    for trace in _both_ways(facts):
        assert (trace.outcome, _needed(trace)) == (W, [])
        assert ("income", "ben") in _to_verify(trace)


def test_unfitness_shown_by_itself_does_not_wait_for_the_disability() -> None:
    claimed = {"benefits": [{"benefit": "railroad_disability"}]}
    ben = OUT | claimed | {"work": OUT["work"] | {"unfit": True} | VERIFIED}
    doctor = _rent(135, type="medical", for_person="ben", **VERIFIED)  # counts if he is disabled
    waits, goes_on = _both_ways(_couple(**ben) | {"expenses": [doctor]})
    assert (waits.outcome, goes_on.outcome) == (W, P)
    assert _value(goes_on, "ineligible_members") == {}
    assert _to_verify(goes_on) == [("disability_benefit", "ben")]
    # A verified "no" is not the last word on it while a disability is to be verified.
    ben["work"] |= {"unfit": False}
    waits, goes_on = _both_ways(_couple(**ben))
    assert _value(goes_on, "ineligible_members") == {"ben": ["SNAP-NOT-VERIFIED"]}


def test_someone_shown_to_be_unfit_is_not_asked_about_the_time_limit() -> None:
    asked = [{"determined_by": "self_reported"}]
    ben = _out(unfit=True, verification="verified") | {"pregnant": None, "findings": asked}
    assert _needed(_decide(_couple(**ben), DECEMBER)) == [("disability_benefit", "ben")]


def _over_the_limit(income: int, *bills: Raw, **kw: Any) -> Raw:
    """Ana is 70, so she has no gross income limit, only the net one ($1,330), which applies
    because Zed is with her (``_beyond_reach``)."""
    income_of = [_income("ana", kw.pop("type", "social_security"), income)]
    facts = _bills(_person("ana", **RUTH), expenses=list(bills), income=income_of, **kw)
    return _beyond_reach(facts)


# Ana's own, which matters once Zed is with her (``_over_the_limit``).
MEDICAL = _rent(
    100, type="medical", fact_id="00000000-0000-4000-8000-000000000001", for_person="ana"
)
PREMIUM = _rent(
    90,
    type="health_insurance_premium",
    fact_id="00000000-0000-4000-8000-000000000002",
    for_person="ana",
)
SUPPORT = _rent(10, type="child_support_paid", fact_id="00000000-0000-4000-8000-000000000003")


@pytest.mark.parametrize("bills", [[MEDICAL], [MEDICAL, PREMIUM], [MEDICAL, SUPPORT]])
def test_nobody_waits_for_proof_of_bills_that_could_not_help(bills: list[Raw]) -> None:
    """2,000 - 217 - 183 = 1,600, and rent of 900 - 800 = 100. That is 1,500 (or 1,485 with the
    child support), and 1,774 without the bills."""
    for trace in _both_ways(_over_the_limit(2000, _rent(900), *bills), NOVEMBER):
        assert (trace.outcome, trace.reason_codes()) == (F, ["SNAP-NET-OVER"])
        assert (_needed(trace), _to_verify(trace)) == ([], [])
        assert _value(trace, "net_income") == 1774
        left_out = _value(trace, "facts_without_effect")  # so that the notice can say so (#144)
        assert [f["fact_id"] for f in left_out] == [bill["fact_id"] for bill in bills]
    # At 1,750 the bills decide it, so they are worth waiting for.
    for trace in _both_ways(_over_the_limit(1750, _rent(900), *bills), NOVEMBER):
        assert (trace.outcome, _value(trace, "monthly_allotment")) == (W, 25)
        assert len(_to_verify(trace)) == len(bills)
        assert _value(trace, "facts_without_effect") is None


def test_an_approval_names_a_bill_that_is_too_small_to_matter() -> None:
    """With an income of $1,500 and no shelter costs she gets the minimum with or without it."""
    for trace in _both_ways(_over_the_limit(1500, MEDICAL), NOVEMBER):
        assert (trace.outcome, _to_verify(trace)) == (P, [])
        (bill,) = _value(trace, "facts_without_effect")
        assert (bill["fact"], bill["fact_id"]) == ("expense", MEDICAL["fact_id"])


def test_nothing_is_named_when_everything_is_verified() -> None:
    trace = _decide(_over_the_limit(1500, MEDICAL | VERIFIED))
    assert (trace.outcome, _value(trace, "facts_without_effect")) == (P, None)


@pytest.mark.parametrize("runs_heat", [False, True])
def test_a_household_waits_if_proof_of_only_some_of_its_bills_could_help(runs_heat: bool) -> None:
    """She earns 2,450 and pays 1,200 for electricity: 1,960 - 217 = 1,743. Without proof, net
    income is 1,743 - 329 = 1,414. With all of it, it is 1,560 - 94 = 1,466, because the utility
    allowance (874) is less than her bill. With the medical bill alone it is 1,560 - 420 = 1,140,
    within the limit of 1,330. A heating bill brings the allowance, or saying that the electric
    bill covers heat."""
    heat = HEAT | {"fact_id": "00000000-0000-4000-8000-000000000004"}
    bills = [_rent(1200, type="electric"), MEDICAL] + ([] if runs_heat else [heat])
    said = {"heating_or_cooling": {"billed": runs_heat}}
    facts = _over_the_limit(2450, *bills, type="wages", **said)
    waits = _decide(facts)
    assert (waits.outcome, _value(waits, "monthly_allotment")) == (W, None)
    allowance = ("heating_or_cooling_billed", None) if runs_heat else ("expense", "ana")
    assert _to_verify(waits) == [("expense", "ana"), allowance]
    facts["expenses"][1] = MEDICAL | VERIFIED
    decided = _decide(facts | {"leave_out_unverified": True})
    assert (decided.outcome, _value(decided, "net_income")) == (P, 1140)
    # With one thing left to prove there is nothing to combine it with.
    facts["expenses"][1] = MEDICAL | {"amount": 0}
    assert _decide(facts).outcome is F


def test_nobody_is_denied_while_a_question_about_a_bill_is_open() -> None:
    """Without the bill she is over the limit. Spread over the year it is $100 a month, with
    which she would get the minimum."""
    yearly = MEDICAL | {"amount": 1200, "frequency": "annually"}
    facts = _over_the_limit(1750, _rent(900), yearly)
    for trace in _both_ways(facts, NOVEMBER):
        assert (trace.outcome, _needed(trace)) == (U, [("average_expenses", "ana")])
    facts["circumstances"]["average_expenses"] = True
    for trace in _both_ways(facts, NOVEMBER):
        assert (trace.outcome, _value(trace, "monthly_allotment")) == (W, 25)


def test_with_the_service_a_bill_still_to_be_proved_can_bring_more() -> None:
    """Gross income is over 130% (3,400 against 2,960) but within 185%, so the TANF-funded
    service every household has (C19) lifts the limits, and there is no net test (C10, #152).
    Without the child support Ana pays, net income is 3,400 - 680 - 217 = 2,503: 808 - 751 = 57.
    With it, net income is 2,103: 808 - 631 = 177. Nobody is asked anything."""
    children = [_person(id, birth_date="2018-03-03") for id in ("ben", "kim")]
    facts = _bills(
        _person("ana"),
        *children,
        relationships=[_relation("parent", "ana", child["id"]) for child in children],
        income=[_income("ana", "wages", 3400)],
        expenses=[SUPPORT | {"amount": 400}],
        circumstances={"farmworker": False},
    )
    waits, without = _both_ways(facts)
    assert _needed(waits) == _needed(without) == []
    assert (waits.outcome, _value(waits, "monthly_allotment")) == (W, 177)
    assert (without.outcome, _value(without, "monthly_allotment")) == (P, 57)
    assert _to_verify(without) == [("expense", "ana")]  # it can still bring the 177


def test_nobody_is_denied_while_their_savings_are_contradicted_as_well() -> None:
    """Without the bill she is over the net limit, and with it she is over the limit for what she
    owns, unless the savings turn out to be less."""
    savings = _owned("savings", 9000, fact_id="00000000-0000-4000-8000-000000000005")
    facts = _over_the_limit(1750, _rent(900), MEDICAL, resources=[savings | CONTRADICTED])
    for trace in _both_ways(facts, NOVEMBER):
        assert (trace.outcome, _value(trace, "monthly_allotment")) == (W, None)
        assert set(_to_verify(trace)) == {("expense", "ana"), ("resource", None)}
    # With that settled, the bill decides. If she does own that much, nothing can help.
    facts["resources"] = [savings | {"value": 900}]
    assert _value(_decide(facts), "monthly_allotment") == 25
    facts["resources"] = [savings]
    assert (_decide(facts).outcome, _to_verify(_decide(facts))) == (F, [])


def test_someone_whose_status_is_not_shown_is_not_passed_over_for_a_denial() -> None:
    """Only bills are. With Ben, other limits count, and the notice would name the wrong ones."""
    facts = _couple(**WORKS | {"status": {"status": "cuban_haitian_entrant"}})
    facts["income"] = [_income("ana", "wages", 5000, hours_per_week=30)]
    for trace in _both_ways(facts):
        assert (trace.outcome, _value(trace, "monthly_allotment")) == (W, None)
        assert _to_verify(trace) == [("immigration_status", "ben")]


def test_a_household_can_first_settle_a_bill_that_another_source_contradicts() -> None:
    """7 CFR 273.2(f)(4)(iv). Medical costs of $20 change nothing, but they may be higher."""
    small = MEDICAL | {"amount": 20}
    facts = _over_the_limit(1000, _rent(700), small)
    trace = _decide(facts)
    assert (trace.outcome, _value(trace, "monthly_allotment"), _to_verify(trace)) == (P, 163, [])
    facts["expenses"][1] = small | CONTRADICTED
    waits, goes_on = _both_ways(facts)
    about_it = [("medical_expense_is_for", "ana"), ("expense", "ana")]
    assert (waits.outcome, _value(waits, "monthly_allotment")) == (W, 163)
    assert _value(waits, "monthly_allotment_without_unverified") == 163
    assert (goes_on.outcome, _value(goes_on, "monthly_allotment")) == (P, 163)
    assert (_to_verify(waits), _to_verify(goes_on)) == (about_it, about_it)


def test_so_can_one_whose_bill_counts_only_once_a_disability_is_shown() -> None:
    """Neither the disability nor medical costs of $30 change what she gets. If the costs turn out
    to be $235, both do: 200 more comes off her income, so she gets $60 more."""
    disabled = {"benefit": "railroad_disability"}
    facts = _bills(
        _person("ana", **WORKS, benefits=[disabled]),
        income=[_income("ana", "wages", 1000)],
        expenses=[MEDICAL | {"amount": 30}],
    )
    trace = _decide(facts)
    assert (trace.outcome, _value(trace, "monthly_allotment"), _to_verify(trace)) == (P, 131, [])
    facts["expenses"][0] |= CONTRADICTED
    waits, goes_on = _both_ways(facts, NOVEMBER)
    assert (waits.outcome, goes_on.outcome, _value(goes_on, "monthly_allotment")) == (W, P, 131)
    assert ("expense", "ana") in _to_verify(waits)
    facts["expenses"][0] |= {"amount": 235} | VERIFIED
    facts["people"][0]["benefits"] = [disabled | VERIFIED]
    assert _value(_decide(facts), "monthly_allotment") == 191


@pytest.mark.parametrize("bill", [MEDICAL, SUPPORT])
def test_nobody_is_denied_over_a_bill_that_another_source_contradicts(bill: Raw) -> None:
    """As reported it could not help, but it may turn out to be more."""
    for trace in _both_ways(_over_the_limit(2000, _rent(900), bill | CONTRADICTED)):
        assert (trace.outcome, _value(trace, "monthly_allotment")) == (W, None)
        assert ("expense", "ana") in _to_verify(trace)


def test_an_amount_is_given_only_where_there_is_one() -> None:
    """With Ben's status verified all of his pay counts, and 3,400 is over 185% for two (3,337),
    where even the TANF-funded service every household has can't help (C19). Until then half of
    it does: 1,700 - 340 - 217 = 1,143 for Ana alone, which brings the minimum."""
    ben = {"status": {"status": "cofa_migrant"}}
    facts = _couple(**ben) | {"income": [_income("ben", "wages", 3400, hours_per_week=30)]}
    waits, goes_on = _both_ways(facts, date(2026, 11, 2))
    assert (waits.outcome, goes_on.outcome) == (W, P)
    assert _value(goes_on, "monthly_allotment") == 25
    assert _value(waits, "monthly_allotment_without_unverified") == 25
    assert "monthly_allotment" not in {i.name for i in waits.inputs}
    assert "monthly_allotment_if_verified" not in {i.name for i in goes_on.inputs}


# -- disqualifications that are not verified (#142) ---------------------------------------

DISQUALIFIED = {
    "intentional_program_violation": "SNAP-DISQ-IPV",
    "work_requirement": "SNAP-DISQ-WORK",
    "fleeing_felon": "SNAP-DISQ-FLEEING",
    "felony_not_in_compliance": "SNAP-DISQ-FELONY",
}
KINDS = sorted(DISQUALIFIED)
IPV = "intentional_program_violation"
RECORD = "00000000-0000-4000-8000-000000000005"
TO_VERIFY = [("disqualifications", "ben")]


def _matched(*kinds: str, verification: str = "unverified") -> Raw:
    """What a check of the records brought, and how far that is verified."""
    record = {"verification": verification, "fact_id": RECORD}
    return {"disqualifications": list(kinds), "disqualification_record": record}


@pytest.mark.parametrize("verification", ["unverified", "pending", "discrepant"])
@pytest.mark.parametrize("kind", DISQUALIFIED)
def test_a_disqualification_bars_nobody_before_it_is_verified(kind: str, verification: str) -> None:
    """7 CFR 273.2(f)(11)(ii), (o)(4), 273.11(n)(5). Only the decision waits for it."""
    facts = _couple(**WORKS, **_matched(kind, verification=verification))
    waits, goes_on = _both_ways(facts)
    assert (waits.outcome, goes_on.outcome) == (W, P)
    for trace in (waits, goes_on):
        assert _value(trace, "member_roles") == {"ana": "member", "ben": "member"}
        assert _value(trace, "ineligible_members") == {}
        assert _value(trace, "monthly_allotment") == 387  # 562 - 175
        assert _value(trace, "facts_to_verify") == [
            {"fact": "disqualifications", "person": "ben", "fact_id": RECORD}
        ]
        assert {name.partition("[")[0] for name in (i.name for i in trace.inputs)} <= RESULTS
    assert _value(waits, "monthly_allotment_without_unverified") == 387
    assert _value(goes_on, "monthly_allotment_if_verified") is None  # that would not be more


@pytest.mark.parametrize("verification", ["verified", "reasonably_compatible", "not_required"])
@pytest.mark.parametrize("kind", DISQUALIFIED)
def test_a_verified_disqualification_counts(kind: str, verification: str) -> None:
    for trace in _both_ways(_couple(**WORKS, **_matched(kind, verification=verification))):
        assert (trace.outcome, _to_verify(trace)) == (P, [])
        assert _value(trace, "ineligible_members") == {"ben": [DISQUALIFIED[kind]]}
        assert _value(trace, "monthly_allotment") == 131  # 306 - 175


@pytest.mark.parametrize(
    ("verification", "outcome"), [("unverified", P), ("pending", P), ("discrepant", W)]
)
def test_a_check_that_found_nothing_is_enough_unless_another_source_contradicts_it(
    verification: str, outcome: Outcome
) -> None:
    checked = _matched(verification=verification)
    waits, goes_on = _both_ways(_couple(**WORKS, **checked))
    assert (waits.outcome, goes_on.outcome) == (outcome, P)
    assert _to_verify(waits) == _to_verify(goes_on) == (TO_VERIFY if outcome is W else [])
    assert _value(waits, "monthly_allotment") == _value(goes_on, "monthly_allotment") == 387
    # A record that doesn't say what the check brought is none.
    for trace in _both_ways(_couple(**WORKS, **checked | {"disqualifications": None})):
        assert (trace.outcome, _needed(trace), _to_verify(trace)) == (U, TO_VERIFY, [])


def test_how_the_income_of_someone_barred_anyway_counts_waits_for_it_too() -> None:
    """Half of Ben's pay counts because of his status, and all of it once the match is verified."""
    ben = {"status": {"status": "undocumented"}} | _matched(IPV)
    pay = [_income("ana", "wages", 1000), _income("ben", "wages", 600)]
    facts = _couple(**ben) | {"income": pay}
    waits, goes_on = _both_ways(facts)
    assert (waits.outcome, goes_on.outcome) == (W, P)
    for trace in (waits, goes_on):
        assert _value(trace, "ineligible_members") == {"ben": ["SNAP-STATUS-INELIGIBLE"]}
        assert _value(trace, "member_roles")["ben"] == "excluded_prorate"
        assert _value(trace, "monthly_allotment") == 59  # 1,300 - 260 - 217 = 823; 306 - 247
        assert _to_verify(trace) == TO_VERIFY
    facts["people"][1] |= _matched(IPV, verification="verified")
    verified = _decide(facts, DECEMBER)
    assert _value(verified, "monthly_allotment") == 25  # 1,600 - 320 - 217 = 1,063
    assert _value(verified, "member_roles")["ben"] == "excluded_full"
    # Without any pay it makes no difference.
    facts = _couple(**ben) | {"income": pay[:1]}
    for trace in _both_ways(facts):
        assert (trace.outcome, _value(trace, "monthly_allotment")) == (P, 131)
        assert _to_verify(trace) == []


def test_a_household_over_the_limits_either_way_is_denied_at_once() -> None:
    facts = _couple(**WORKS, **_matched(IPV)) | {"income": [_income("ana", "wages", 5000)]}
    for trace in _both_ways(facts):
        assert (trace.outcome, _to_verify(trace)) == (F, [])
        assert trace.reason_codes() == ["SNAP-GROSS-OVER", "SNAP-NET-OVER"]


# All that Ben owns counts, unless he is out over a work requirement. Then Ana, who receives SSI,
# is all there is to look at (7 CFR 273.2(j)(2)(ix)(E)). With her pension they are over 200%, so
# the TANF-funded service every household has can't lift the limits (C19).
SAVINGS = _couple(**WORKS) | {
    "income": [_income("ana", "ssi", 900), _income("ana", "pension", 2800)],
    "resources": [_owned("savings", 9000, "ben")],
}
# None of the rent counts that Ben pays as a student, but all of it if he is disqualified. Ana's net
# income is 1,533 without it, and 1,533 - (1,200 - 766.50) with it. The limit is 1,330, which
# applies because Zed is with them (``_beyond_reach``).
RENT = _beyond_reach(
    _couple(enrollment=STUDENT, work={"unfit": False, "weekly_hours": 0})
    | {"income": [_income("ana", "social_security", 1750)], "expenses": [_rent(1200, "ben")]}
)
RENT["people"][0]["birth_date"] = "1956-01-15"


def _with_ben(facts: Raw, ben: Raw) -> Raw:
    return facts | {"people": [p | ben if p["id"] == "ben" else p for p in facts["people"]]}


@pytest.mark.parametrize(
    ("facts", "kind", "allotment"),
    [(SAVINGS, "work_requirement", 25), *((RENT, kind, 25) for kind in DISQUALIFIED)],
)
def test_nobody_is_denied_while_verifying_a_disqualification_could_help(
    facts: Raw, kind: str, allotment: int
) -> None:
    for trace in _both_ways(_with_ben(facts, _matched(kind))):
        assert (trace.outcome, _to_verify(trace)) == (W, TO_VERIFY)
        assert _value(trace, "monthly_allotment") is None
    verified = _decide(_with_ben(facts, _matched(kind, verification="verified")), DECEMBER)
    assert (verified.outcome, _value(verified, "monthly_allotment")) == (P, allotment)
    nothing_found = _decide(_with_ben(facts, _matched()), DECEMBER)
    assert nothing_found.outcome is F


@pytest.mark.parametrize("kind", [IPV, "fleeing_felon", "felony_not_in_compliance"])
def test_a_disqualification_that_could_not_help_does_not_hold_up_a_denial(kind: str) -> None:
    """What these members own still counts, and the household can't be eligible through SSI."""
    for trace in _both_ways(_with_ben(SAVINGS, _matched(kind))):
        assert (trace.outcome, _to_verify(trace)) == (F, [])
        assert trace.reason_codes() == ["SNAP-RESOURCES-OVER", "SNAP-NET-OVER"]


@pytest.mark.parametrize(
    "found",
    [
        _matched(IPV, "fleeing_felon"),
        _matched(IPV, verification="discrepant"),
        _matched(verification="discrepant"),
    ],
)
def test_a_denial_waits_for_several_and_for_what_another_source_contradicts(found: Raw) -> None:
    """Nobody can say what it will turn out to be. 7 CFR 273.2(f)(4)(iv)."""
    for trace in _both_ways(_with_ben(SAVINGS, found)):
        assert (trace.outcome, _to_verify(trace)) == (W, TO_VERIFY)


def test_a_denial_waits_for_the_disqualifications_of_two_people() -> None:
    facts = _with_ben(SAVINGS, _matched(IPV))
    facts["people"][0] = facts["people"][0] | _matched(IPV)
    for trace in _both_ways(facts):
        assert trace.outcome is W
        assert _to_verify(trace) == [("disqualifications", "ana"), *TO_VERIFY]


def test_what_a_tanf_funded_service_brings_ends_only_once_it_is_verified() -> None:
    """Their income is over the limit of $2,345 for two, and of $1,729 for one, but within $3,337,
    the limit of the TANF-funded service every household has (C19). A program violation ends that
    only once it is verified (7 CFR 273.2(j)(2)(vii)(A); RICR 1.4(G)(1)(a))."""
    facts = _couple(**WORKS) | {"income": [_income("ana", "wages", 2800, hours_per_week=30)]}
    for answer in SERVICE:
        facts |= {"circumstances": SERVICE[answer]}
        _, goes_on = _both_ways(_with_ben(facts, _matched(IPV)))
        assert (goes_on.outcome, _needed(goes_on)) == (P, [])
        assert _decide(_with_ben(facts, _matched(IPV, verification="verified"))).outcome is F


def test_a_disqualification_and_a_bill_wait_side_by_side() -> None:
    """583 - (391.50 - 291.50) = 483 without the heating bill; nothing is left with it."""
    facts = _couple(**WORKS, **_matched(IPV)) | {"expenses": [_rent(391.5), HEAT]}
    waits, goes_on = _both_ways(facts)
    assert (waits.outcome, goes_on.outcome) == (W, P)
    for trace in (waits, goes_on):
        assert _to_verify(trace) == [("expense", "ana"), *TO_VERIFY]
    amounts = [
        (_value(waits, "monthly_allotment"), _value(waits, "monthly_allotment_without_unverified")),
        (_value(goes_on, "monthly_allotment_if_verified"), _value(goes_on, "monthly_allotment")),
    ]
    assert amounts == [(562, 417), (562, 417)]


def test_whether_it_matters_is_open_while_something_else_is() -> None:
    """Ben can't take part as a student, and he has no income. But what Ana earns isn't verified."""
    student = {"enrollment": STUDENT, "work": {"unfit": False, "weekly_hours": 0}}
    facts = _couple(**student, **_matched(IPV))
    for trace in _both_ways(facts):
        assert (trace.outcome, _to_verify(trace)) == (P, [])
    facts["income"] = [_income("ana", "wages", 1000, **UNVERIFIED)]
    for trace in _both_ways(facts):
        assert (trace.outcome, _to_verify(trace)) == (W, [("income", "ana"), *TO_VERIFY])


def test_who_takes_part_is_part_of_the_decision_even_if_the_benefit_is_the_same() -> None:
    """2,300 - 217 = 2,083 is too much for more than the minimum, for two people or for one. But
    only who takes part gets SNAP."""
    facts = _couple(birth_date="1960-02-02") | {
        "income": [_income("ana", "social_security", 2300)],
        "circumstances": SERVICE["yes"],
    }
    facts["people"][0]["birth_date"] = "1956-01-15"
    sanctioned = _with_ben(facts, _matched("work_requirement", verification="verified"))
    with_him, without_him = _decide(facts, DECEMBER), _decide(sanctioned, DECEMBER)
    assert _value(with_him, "member_roles")["ben"] == "member"
    assert _value(without_him, "member_roles")["ben"] == "excluded_full"
    for name in ("monthly_allotment", "certification_end", "report_income_over"):
        assert _value(with_him, name) == _value(without_him, name)
    waits, goes_on = _both_ways(_with_ben(facts, _matched("work_requirement")))
    assert (waits.outcome, goes_on.outcome) == (W, P)
    assert _to_verify(waits) == _to_verify(goes_on) == TO_VERIFY


def test_what_else_is_missing_is_asked_before_it_is_verified() -> None:
    """Someone known to be disqualified isn't asked anything else. Ben is."""
    for trace in _both_ways(_couple(**WORKS, **_matched(IPV), ssn=None)):
        assert (trace.outcome, _needed(trace)) == (U, [("ssn", "ben")])
        assert _to_verify(trace) == TO_VERIFY
        assert _value(trace, "monthly_allotment") is None
    verified = _couple(**WORKS, **_matched(IPV, verification="verified"), ssn=None)
    assert (_decide(verified).outcome, _needed(_decide(verified))) == (P, [])


# -- what another source contradicts (#145) ------------------------------------------------

NOT_ENROLLED = {"level": None, "enrollment": "not_enrolled"}
# One record for each, so that it can be told which one has to be settled.
RECORDS = {
    n: {"fact_id": f"00000000-0000-4000-8000-0000000001{n:02d}"} | CONTRADICTED for n in range(3)
}


def _settled(facts: Raw) -> Raw:
    """The same application, once everything on it turned out to be as reported."""
    facts = copy.deepcopy(facts)
    _verify_everything(facts)
    return facts


def test_every_answer_on_a_record_in_doubt_is_listed() -> None:
    """A record is verified as a whole, so any of its answers can be the one that is wrong."""
    waits, goes_on = _both_ways(_couple(**_out(**RECORDS[0])))
    on_it = {"unfit", "weekly_work_hours", "complying_with_tanf_work", "cares_for_incapacitated"}
    on_it |= {"unemployment_compensation", "treatment_program", "indian", "waived_area"}
    on_it |= {"unpaid_work_hours", "work_program_hours", "workfare", "countable_months_used"}
    on_it |= {"worked_80_hours_in_30_days", "lost_regaining_work"}
    listed = _value(waits, "facts_to_verify")
    assert {f["fact"] for f in listed} == on_it
    assert {(f["person"], f["fact_id"]) for f in listed} == {("ben", RECORDS[0]["fact_id"])}
    assert (waits.outcome, _value(waits, "monthly_allotment")) == (W, 387)  # as if he can take part
    assert (goes_on.outcome, _value(goes_on, "monthly_allotment")) == (P, 131)


def test_so_is_every_answer_on_a_school_record() -> None:
    """As a student who cares for a child of 8, and as someone out of months who says no."""
    study = STUDENT | {"adequate_child_care": True} | RECORDS[0]
    facts = _couple(enrollment=study, work={"unfit": False} | VERIFIED)
    facts["people"].append(_person("kim", birth_date="2018-03-03"))
    for group in ("living_together", "purchase_and_prepare_together"):
        facts[group] = [["ana", "ben", "kim"]]
    facts["relationships"].append(_relation("parent", "ben", "kim"))
    answers = {"enrolled_half_time", "full_time", "work_study", "on_the_job_training"}
    answers |= {"training_program_placement", "adequate_child_care"}
    assert set(_to_verify(_decide(facts))) == {(name, "ben") for name in answers}
    facts = _couple(**_out(**VERIFIED), enrollment=NOT_ENROLLED | RECORDS[0])
    names = ("enrolled_half_time", "in_school_or_training_half_time")
    assert set(_to_verify(_decide(facts, DECEMBER))) == {(name, "ben") for name in names}


@pytest.mark.parametrize(
    ("ben", "fact"),
    [
        ({"place_record": CONTRADICTED}, "living_arrangement"),
        ({"lives_with_record": CONTRADICTED}, "lives_together"),
        ({"living": {"arrangement": "none"} | CONTRADICTED}, "arrangement"),
        (
            {"enrollment": STUDENT | NOT_ENROLLED | CONTRADICTED},
            "enrolled_half_time",
        ),
        ({"enrollment": STUDENT | {"work_study": True} | CONTRADICTED}, "work_study"),
    ],
)
def test_the_choice_to_leave_out_what_is_not_verified_does_not_settle_everything(
    ben: Raw, fact: str
) -> None:
    """Who is in the household turns on these, or whether his income counts at all. He has no
    work, and a month left."""
    facts = _couple(**_out(countable_months=[]) | ben)
    for trace in _both_ways(facts):
        assert (trace.outcome, _needed(trace)) == (W, [])
        assert (fact, "ben") in _to_verify(trace)
        assert _value(trace, "monthly_allotment") == 387
        assert _value(trace, "monthly_allotment_without_unverified") is None
    assert _decide(_settled(facts), DECEMBER).outcome is P


def test_nor_does_it_settle_an_age_or_whose_meals_they_share() -> None:
    """From 60 on, shelter costs count without a limit. Only a couple is one household anyway."""
    month_left = _out(countable_months=[])
    old = _couple(**month_left, birth_record=CONTRADICTED) | {"expenses": [_rent(1900)]}
    meals = _couple(**month_left, eats_with_record=CONTRADICTED) | {"relationships": []}
    for person in (person for facts in (old, meals) for person in facts["people"]):
        person["living"] = {"arrangement": "none"}
    old["income"] = [_income("ana", "wages", 2000, hours_per_week=30)]
    for facts, fact in ((old, "birth_date"), (meals, "eats_together")):
        for trace in _both_ways(facts):
            assert (trace.outcome, _to_verify(trace)) == (W, [(fact, "ben")])
            assert _value(trace, "monthly_allotment_without_unverified") is None
        assert _decide(_settled(facts), DECEMBER).outcome is P


def test_of_someone_who_lives_elsewhere_only_that_has_to_be_settled() -> None:
    doubted = {"birth_record": CONTRADICTED, "place_record": CONTRADICTED}
    doubted |= {"lives_with_record": RECORDS[0], "eats_with_record": CONTRADICTED}
    facts = _couple(**WORKS, **doubted, living={"arrangement": "none"} | CONTRADICTED)
    facts |= {"living_together": [["ben"], ["ana"]], "purchase_and_prepare_together": [["ana"]]}
    facts["relationships"][0] |= CONTRADICTED
    waits = _decide(facts, DECEMBER)
    assert (waits.outcome, _to_verify(waits)) == (W, [("lives_together", "ben")])
    assert _value(waits, "facts_to_verify")[0]["fact_id"] == RECORDS[0]["fact_id"]
    assert (_value(waits, "household"), _value(waits, "monthly_allotment")) == (["ana"], 131)


def test_each_relationship_of_a_child_is_settled_by_itself() -> None:
    facts = _case(
        *(_person(id, living={"arrangement": "none"}) for id in ("ana", "ben")),
        _person("kim", birth_date="2018-03-03", enrollment=None),
        relationships=[
            _relation("parent", "ana", "kim") | RECORDS[0],
            _relation("parent", "ben", "kim") | RECORDS[1],
            _relation("spouse", "ana", "ben") | VERIFIED,
        ],
    )
    # Kim lives and eats with them, so she is in the household however they are related: both
    # are tried together, and nothing waits (#204).
    trace = _decide(facts)
    assert _value(trace, "facts_to_verify") == []
    step = next(n for n in trace.walk() if n.label == "Another source has different information")
    assert len(step.inputs) == 2
    # Once Kim buys food on her own, whether she is their child decides it: they are listed apart.
    facts["purchase_and_prepare_together"] = [["ana", "ben"], ["kim"]]
    assert _value(_decide(facts), "facts_to_verify") == [
        {"fact": "relationship", "person": "kim", "fact_id": RECORDS[n]["fact_id"]} for n in (0, 1)
    ]


@pytest.mark.parametrize(
    ("ana", "fact", "reason"),
    [
        (
            {"living_arrangement": "nursing_facility", "place_record": CONTRADICTED},
            "living_arrangement",
            "SNAP-HH-RESIDENCE",
        ),
        (
            {
                "enrollment": STUDENT,
                "work": {"unfit": False} | VERIFIED,
                "birth_record": CONTRADICTED,
            },
            "birth_date",
            "SNAP-HH-NO-ELIGIBLE-MEMBER",
        ),
        (
            {"status": {"status": "undocumented"} | CONTRADICTED},
            "immigration_status",
            "SNAP-HH-NO-ELIGIBLE-MEMBER",
        ),
        (
            {"enrollment": STUDENT | CONTRADICTED, "work": {"unfit": False} | VERIFIED},
            "enrolled_half_time",
            "SNAP-HH-NO-ELIGIBLE-MEMBER",
        ),
    ],
)
def test_an_applicant_is_turned_down_only_once_it_is_settled(
    ana: Raw, fact: str, reason: str
) -> None:
    facts = _case(_person("ana", **ana))
    for trace in _both_ways(facts, date(2026, 11, 2)):
        assert (trace.outcome, trace.reason_codes()) == (W, [])
        assert (fact, "ana") in _to_verify(trace)
    settled = _decide(_settled(facts))
    assert (settled.outcome, settled.reason_codes()) == (F, [reason])


def test_an_applicant_without_a_status_is_turned_down_whatever_their_age_or_home() -> None:
    nobody = _person("ana", status={"status": "undocumented"} | VERIFIED)
    somewhere = {"place_record": CONTRADICTED, "living_arrangement": "shelter", "living": None}
    for doubt in ({"birth_record": CONTRADICTED}, somewhere):
        trace = _decide(_case(nobody | doubt), DECEMBER)
        assert (trace.outcome, trace.reason_codes()) == (F, ["SNAP-HH-NO-ELIGIBLE-MEMBER"])
        assert _to_verify(trace) == []


def test_a_place_nobody_can_tell_is_asked_for_and_not_verified_first() -> None:
    facts = _couple(**WORKS, living_arrangement="other", place_record=CONTRADICTED)
    trace = _decide(facts, DECEMBER)
    assert (trace.outcome, _needed(trace)) == (U, [("living_arrangement", "ben")])
    assert _to_verify(trace) == []


def test_hours_that_another_source_contradicts_are_settled_before_others_are_verified() -> None:
    """Each job has its own record, and the rules name one."""
    jobs = [
        _income("ben", "wages", 300, hours_per_week=10, hours_record=record)
        for record in (UNVERIFIED, RECORDS[0], VERIFIED)
    ]
    facts = _couple(**_out(weekly_hours=None) | {"living": {"arrangement": "none"}})
    facts["income"] += jobs
    trace = _decide(facts, DECEMBER)
    hours = [f for f in _value(trace, "facts_to_verify") if f["fact"] == "weekly_work_hours"]
    assert [f["fact_id"] for f in hours] == [RECORDS[0]["fact_id"]]


def test_a_student_whose_disability_is_in_doubt_is_not_turned_down_or_let_in() -> None:
    """Someone with disability benefits is unfit for work, which exempts a student."""
    disabled = {"benefits": [{"benefit": "railroad_disability"} | RECORDS[0]]}
    ben = {"enrollment": STUDENT, "work": {"unfit": False} | VERIFIED} | disabled
    facts = _couple(**ben)
    for trace in _both_ways(facts):
        assert (trace.outcome, _to_verify(trace)) == (W, [("disability_benefit", "ben")])
    assert _value(_decide(_settled(facts)), "ineligible_members") == {}
    facts["people"][1]["benefits"] = [{"benefit": "none"} | VERIFIED]
    assert _value(_decide(facts), "ineligible_members") == {"ben": [STUDENT_CODE]}


@pytest.mark.parametrize("covered", [True, False])
def test_whom_the_grant_covers_is_settled_where_the_student_rule_goes_by_it(covered: bool) -> None:
    """7 CFR 273.5(b)(3)."""
    ben = {"enrollment": STUDENT, "work": {"unfit": False} | VERIFIED}
    facts = _couple(**ben, ri_works={"covered": covered} | RECORDS[0])
    facts["people"][0]["ri_works"] = {"covered": True} | VERIFIED
    facts["income"] = [_income("ana", "tanf", 554)]
    trace = _decide(facts)
    assert (trace.outcome, _to_verify(trace)) == (W, [("receives_tanf", "ben")])
    left_out = {} if covered else {"ben": [STUDENT_CODE]}
    assert _value(_decide(_settled(facts)), "ineligible_members") == left_out


@pytest.mark.parametrize("against", ["income", "savings"])
def test_a_grant_that_another_source_knows_of_can_cover_the_others_too(against: str) -> None:
    """Ana said that no grant covers her, so nobody asked Ben. If there is one after all, it can
    cover both, and then no limit applies (7 CFR 273.2(j)(2)(i), RICR 1.5.1(A)(1)). Their 3,400
    is over 185% for two (3,337), where the TANF-funded service every household has can't help
    (C19). Their savings are over a limit too, or not."""
    facts = _couple(**WORKS, ri_works=None)
    facts["people"][0] |= WORKS | {"ri_works": {"covered": False} | RECORDS[0]}
    facts["income"] = [_income("ana", "wages", 3400, hours_per_week=35)]
    facts["resources"] = [_owned("savings", 9000, "ben")] if against == "savings" else []
    trace = _decide(facts, DECEMBER)
    assert (trace.outcome, _needed(trace)) == (U, [("receives_tanf", "ben")])
    assert _to_verify(trace) == [("receives_tanf", "ana")]
    for covered, outcome in ((True, P), (False, F)):
        settled = copy.deepcopy(facts)
        for person in settled["people"]:
            person["ri_works"] = {"covered": covered} | VERIFIED
        assert _decide(settled, DECEMBER).outcome is outcome
    # Once it is settled that Ana has no grant, there is nothing to ask Ben about.
    facts["people"][0]["ri_works"] = {"covered": False} | VERIFIED
    assert _decide(facts, DECEMBER).outcome is F


def test_a_grant_of_someone_outside_the_household_can_cover_them() -> None:
    """It is on record for whoever it is paid to. They need not share meals, and whoever is
    recorded as living elsewhere can be covered by the same grant."""
    facts = _couple(**WORKS, ri_works=None)
    facts["people"][0] |= WORKS | {"ri_works": {"covered": True} | VERIFIED}
    facts |= {"relationships": [], "purchase_and_prepare_together": [["ben"]], "applicant": "ben"}
    facts["income"] = [_income("ben", "wages", 2800, hours_per_week=35)]
    for person in facts["people"]:
        person["living"] = {"arrangement": "none"}
    trace = _decide(facts, DECEMBER)
    assert _value(trace, "household") == ["ben"]
    assert (trace.outcome, _needed(trace)) == (U, [("receives_tanf", "ben")])
    for verification in (VERIFIED, CONTRADICTED):  # wherever she turns out to live
        facts["people"][0]["lives_with_record"] = verification
        for homes in ([["ana"], ["ben"]], [["ana", "ben"]]):
            trace = _decide(facts | {"living_together": homes}, DECEMBER)
            assert ("receives_tanf", "ben") in _needed(trace), (homes, verification)
            assert trace.outcome is U
    facts["people"][0]["ri_works"] = {"covered": False} | VERIFIED
    assert _decide(facts, DECEMBER).outcome is F


@pytest.mark.parametrize("authorized", [True, False])
def test_a_service_in_doubt_is_never_settled_because_every_household_has_one(
    authorized: bool,
) -> None:
    """Every household has the TANF-funded service (RICR 1.5.1(A)(7), (H)(1)(a); C19), so what
    another source says about it changes nothing. The farm work on the same record still has to be
    settled, unless the household is over 185% of poverty anyway."""
    farm_work = ("migrant_or_seasonal_farmworker", None)
    expected = {1000: (W, [farm_work]), 1800: (W, [farm_work]), 3000: (F, [])}
    for wages, waits in expected.items():
        facts = _case(
            _person("ana"),
            income=[_income("ana", "wages", wages, hours_per_week=30)],
            circumstances={"farmworker": False, "tanf_funded_service": authorized} | CONTRADICTED,
        )
        trace = _decide(facts)
        assert (trace.outcome, _to_verify(trace)) == waits, wages


# -- what nobody has to wait for, and what has to be settled all the same (#145) -------------


def _alone(**about: Any) -> Raw:
    """Ana alone, without income. ``about`` her, or with a capital letter about the household."""
    household = {k.lower(): about.pop(k) for k in [*about] if k[0].isupper()}
    return _case(_person("ana", **about), **{"energy_assistance": {"received": False}} | household)


@pytest.mark.parametrize(
    "kind", ["social_security", "tanf", "pension", "wages", "ssi", "unemployment"]
)
@pytest.mark.parametrize("amount", [0, 900])
def test_an_income_in_doubt_can_turn_out_to_be_what_lets_someone_in(kind: str, amount: int) -> None:
    """Unemployment compensation, SSI or enough earnings except someone from the time limit."""
    income = _income("ana", kind, amount, hours_per_week=10) | RECORDS[0]
    facts = _alone(**_out(), Income=[income], benefits=[{"benefit": "none"} | VERIFIED])
    for trace in _both_ways(facts):
        assert (trace.outcome, trace.reason_codes()) == (W, [])
        assert RECORDS[0]["fact_id"] in {f["fact_id"] for f in _value(trace, "facts_to_verify")}
    if kind in ("social_security", "tanf", "pension", "wages"):
        assert _decide(_settled(facts), DECEMBER).outcome is F


@pytest.mark.parametrize(
    "barred",
    [
        {"status": {"status": "undocumented"} | VERIFIED},
        {"ssn": "refused", "ssn_record": VERIFIED},
        {"disqualifications": ["fleeing_felon"], "disqualification_record": VERIFIED},
    ],
)
def test_an_income_in_doubt_does_not_hold_up_what_no_income_could_change(barred: Raw) -> None:
    facts = _alone(**_out() | barred, Income=[_income("ana", "tanf", 900) | CONTRADICTED])
    assert _decide(facts, DECEMBER).outcome is F


def test_the_income_of_a_student_who_is_out_is_settled_if_it_could_let_them_in() -> None:
    facts = _couple(enrollment=STUDENT, work={"unfit": False} | VERIFIED)
    assert _decide(facts, DECEMBER).outcome is P
    facts["income"].append(_income("ben", "pension", 100) | RECORDS[0])
    facts["people"][1]["benefits"] = [{"benefit": "none"} | VERIFIED]
    trace = _decide(facts, DECEMBER)
    assert (trace.outcome, _to_verify(trace)) == (W, [("income", "ben")])


def test_so_can_it_for_a_permanent_resident_without_another_condition() -> None:
    """SSI, for example, shows a disability."""
    resident = {"status": RESIDENT | {"qualifying_quarters": 0}, "benefits": [{"benefit": "none"}]}
    resident["conditions"] = {"earlier_statuses": []} | VERIFIED
    facts = _alone(**WORKS | resident, Income=[_income("ana", "pension", 900) | CONTRADICTED])
    facts["people"][0]["benefits"][0] |= VERIFIED
    trace = _decide(facts, DECEMBER)
    assert (trace.outcome, _to_verify(trace)) == (W, [("income", "ana")])
    assert _decide(_settled(facts), DECEMBER).outcome is F


ELDERLY = {"birth_date": "1964-05-01"}  # 62: the time limit still applies


@pytest.mark.parametrize("benefit", [True, False])
def test_a_disability_lifts_the_time_limit_until_they_are_65(benefit: bool) -> None:
    """7 CFR 273.24(c)(2)(i). At 60 they count as elderly, but the time limit goes on."""
    received = "railroad_disability" if benefit else "none"
    shown = {"benefits": [{"benefit": received} | VERIFIED]}
    trace = _decide(_alone(**_out() | ELDERLY | shown), DECEMBER)
    assert trace.outcome is (P if benefit else F)
    claimed = {"benefits": [{"benefit": "railroad_disability"} | UNVERIFIED]}
    waits = _decide(_alone(**_out() | ELDERLY | claimed), DECEMBER)
    assert (waits.outcome, _to_verify(waits)) == (W, [("disability_benefit", "ana")])
    # With SSI it is the same, and nobody has to say more.
    ssi = [_income("ana", "ssi", 600)]
    assert _decide(_alone(**_out() | ELDERLY, Income=ssi), DECEMBER).outcome is P


def test_someone_over_60_is_asked_about_a_disability_only_if_it_could_let_them_in() -> None:
    paid = [_income("ana", "social_security", 600)]
    out = _decide(_alone(**_out() | ELDERLY, Income=paid), DECEMBER)
    assert (out.outcome, _needed(out)) == (U, [("disability_benefit", "ana")])
    assert _decide(_alone(**_out(indian=True) | ELDERLY, Income=paid), DECEMBER).outcome is P
    # The same for a permanent resident of any age: receiving such a benefit is a condition.
    resident = {"birth_date": "1950-05-01", "conditions": VERIFIED}
    for quarters, expected in ((0, U), (40, P)):
        status = RESIDENT | {"qualifying_quarters": quarters} | VERIFIED
        trace = _decide(_alone(**resident, status=status, Income=paid), DECEMBER)
        assert trace.outcome is expected
        assert (("disability_benefit", "ana") in _needed(trace)) is (expected is U)


def test_a_disability_is_settled_if_it_could_let_them_in() -> None:
    """It lifts the time limit, and it is one of the conditions for permanent residents."""
    resident = WORKS | {"status": RESIDENT | {"qualifying_quarters": 0}, "conditions": VERIFIED}
    resident["conditions"] = {"earlier_statuses": []} | VERIFIED
    for who in (_out(), resident):
        for said, settled in (("none", F), ("railroad_disability", P)):
            facts = _alone(**who, benefits=[{"benefit": said} | CONTRADICTED])
            trace = _decide(facts, DECEMBER)
            name = "reported_disabled" if said == "none" else "disability_benefit"
            assert (trace.outcome, _to_verify(trace)) == (W, [(name, "ana")])
            assert _decide(_settled(facts), DECEMBER).outcome is settled


def test_over_60_a_status_in_doubt_raises_no_question_about_a_disability() -> None:
    """Only a permanent resident can qualify through one."""
    finding = {"determined_by": "ssa"} | UNVERIFIED
    facts = _alone(**WORKS | ELDERLY, status={"status": "us_citizen"} | CONTRADICTED)
    facts["people"][0]["findings"] = [finding]
    assert _to_verify(_decide(facts, DECEMBER)) == [("immigration_status", "ana")]
    facts["people"][0]["status"] = None
    assert _needed(_decide(facts, DECEMBER)) == [("immigration_status", "ana")]


@pytest.mark.parametrize(
    "ben",
    [
        # He won't give a number, so his status and his work make no difference.
        {"ssn": "refused", "ssn_record": VERIFIED, "status": RESIDENT | CONTRADICTED}
        | {"conditions": VERIFIED}
        | WORKS,
        {"ssn": "refused", "ssn_record": VERIFIED} | _out(**CONTRADICTED),
        # A student who cannot take part: how long he may take part makes none either.
        {"enrollment": STUDENT, "pregnant": True, "pregnancy_record": CONTRADICTED}
        | {"work": {"unfit": False, "countable_months": []} | VERIFIED},
        # Nor does a status that is only unverified.
        {"enrollment": STUDENT, "work": {"unfit": False} | VERIFIED}
        | {"status": RESIDENT | {"qualifying_quarters": 40} | UNVERIFIED, "conditions": VERIFIED},
    ],
)
def test_nobody_waits_over_someone_who_is_out_anyway(ben: Raw) -> None:
    trace = _decide(_couple(**ben), DECEMBER)
    assert (trace.outcome, _to_verify(trace)) == (P, [])
    assert list(_value(trace, "ineligible_members")) == ["ben"]


def test_a_permanent_resident_whose_status_is_in_doubt_can_be_left_out() -> None:
    resident = RESIDENT | {"qualifying_quarters": 40} | CONTRADICTED
    facts = _couple(**WORKS, status=resident, conditions={"earlier_statuses": []} | VERIFIED)
    waits, goes_on = _both_ways(facts)
    assert (waits.outcome, _to_verify(waits)) == (W, [("immigration_status", "ben")])
    assert (goes_on.outcome, list(_value(goes_on, "ineligible_members"))) == (P, ["ben"])


def test_a_student_waits_for_a_status_in_doubt_while_more_is_to_be_asked_about_it() -> None:
    """Without a status his income would count, and none of a student's does."""
    facts = _couple(enrollment=STUDENT, work={"unfit": False} | VERIFIED)
    facts["people"][1]["status"] = RESIDENT | CONTRADICTED  # nobody has asked about the conditions
    facts["income"].append(_income("ben", "wages", 300, hours_per_week=10))
    trace = _decide(facts, DECEMBER)
    assert (trace.outcome, _to_verify(trace)) == (W, [("immigration_status", "ben")])
    # Without an income of his own, it makes no difference (#204).
    facts["income"].pop()
    assert (_decide(facts, DECEMBER).outcome, _to_verify(_decide(facts, DECEMBER))) == (P, [])


def test_unemployment_compensation_is_shown_by_the_income_whatever_else_is_in_doubt() -> None:
    facts = _couple(**_out(unemployment_claim=True, **CONTRADICTED))
    facts["income"].append(_income("ben", "unemployment", 100))
    trace = _decide(facts, DECEMBER)
    assert (trace.outcome, _to_verify(trace)) == (P, [])


def test_pay_that_is_only_not_verified_is_listed_once() -> None:
    facts = _alone(**_out(**CONTRADICTED), Income=[_income("ana", "wages", 100) | UNVERIFIED])
    facts["income"][0]["hours_per_week"] = 5
    listed = _to_verify(_decide(facts, DECEMBER))
    assert ("income", "ana") in listed
    assert ("weekly_earnings", "ana") not in listed


def test_the_hours_to_verify_are_those_that_are_not_verified() -> None:
    """Two jobs of 10 hours each are enough only together."""
    facts = _couple(**_out(weekly_hours=None))
    facts["income"] += [
        _income("ben", "wages", 300, hours_per_week=10, hours_record=record)
        for record in (VERIFIED, RECORDS[0] | UNVERIFIED)
    ]
    trace = _decide(facts, DECEMBER)
    assert (trace.outcome, _to_verify(trace)) == (W, [("weekly_work_hours", "ben")])
    assert _value(trace, "facts_to_verify")[0]["fact_id"] == RECORDS[0]["fact_id"]


def test_a_boarder_is_turned_down_only_once_it_is_known_where_they_live() -> None:
    """In a shelter they would be a household of their own (7 CFR 273.1(b)(7)(vi))."""
    boards = {"arrangement": "boarder", "pays_reasonable_board": True}
    for where, expected in ((None, U), ("private_residence", F), ("shelter", P)):
        trace = _decide(_alone(**WORKS, living=boards, living_arrangement=where), DECEMBER)
        assert trace.outcome is expected, where
        if expected is U:
            assert ("living_arrangement", "ana") in _needed(trace)


@pytest.mark.parametrize(("verification", "outcome"), [("unverified", W), ("verified", F)])
def test_a_status_still_to_be_verified_can_decide_whether_everyone_is_assisted(
    verification: str, outcome: Outcome
) -> None:
    """Ben has used his months under the time limit, so he is out. If his status doesn't qualify
    either, he need not receive assistance for Ana's SSI to be enough (7 CFR 273.2(j)(2)(ix))."""
    status = RESIDENT | {"qualifying_quarters": 0, "granted_on": "2024-01-01"} | VERIFIED
    asylee = {"earlier_statuses": ["asylee"], "verification": verification}
    facts = _couple(status=status, conditions=asylee, work=OUT_OF_MONTHS, pregnant=False)
    facts["income"] = _over_the_service()
    facts["resources"] = [_owned("savings", 9000, owners=[{"person": "ben"} | VERIFIED])]
    trace = _decide(facts, DECEMBER)
    assert trace.outcome is outcome
    if outcome is W:
        assert _to_verify(trace) == [("earlier_statuses", "ben")]
        facts["people"][1]["conditions"] = {"earlier_statuses": [], "verification": "verified"}
        assert _decide(facts, DECEMBER).outcome is P


def _left_aside(**ben: Any) -> Raw:
    """Ana receives SSI. Ben has used his months under the time limit, so he is out, and his
    savings are over the limit. Nobody looks at them if he is out for a reason that need not be
    covered as well."""
    facts = _couple(**{"work": OUT_OF_MONTHS, "pregnant": False} | ben)
    facts["income"] = _over_the_service()
    facts["resources"] = [_owned("savings", 9000, owners=[{"person": "ben"} | VERIFIED])]
    return facts


@pytest.mark.parametrize(
    ("kinds", "record", "outcome"),
    [
        ([], VERIFIED, F),
        ([], UNVERIFIED, F),
        ([], CONTRADICTED, W),
        (["work_requirement"], UNVERIFIED, W),
        (["work_requirement"], VERIFIED, P),
        (["fleeing_felon"], UNVERIFIED, F),
        (["fleeing_felon"], CONTRADICTED, W),
        (["fleeing_felon"], VERIFIED, F),
        (None, None, U),
    ],
)
def test_so_can_a_work_requirement_that_is_not_settled(
    kinds: list[str] | None, record: Raw | None, outcome: Outcome
) -> None:
    """7 CFR 273.2(j)(2)(ix)(C)."""
    facts = _left_aside(disqualifications=kinds, disqualification_record=record)
    trace = _decide(facts, DECEMBER)
    assert trace.outcome is outcome
    open_facts = _to_verify(trace) if outcome is W else _needed(trace)
    assert open_facts == ([("disqualifications", "ben")] if outcome in (U, W) else [])
    if outcome is W:  # nor can it be left out when the 30 days are over
        goes_on = _decide(facts | {"leave_out_unverified": True}, DECEMBER)
        assert (goes_on.outcome, _to_verify(goes_on)) == (W, [("disqualifications", "ben")])


@pytest.mark.parametrize(
    ("kinds", "record"), [([], CONTRADICTED), (["work_requirement"], UNVERIFIED)]
)
def test_it_is_settled_together_with_whom_the_grant_covers(kinds: list[str], record: Raw) -> None:
    """Neither would be enough for both of them, so they are asked about at once. Ana's 3,400 is
    over 185% for one (2,461), where the TANF-funded service every household has can't help."""
    facts = _left_aside(disqualifications=kinds, disqualification_record=record)
    facts["people"][0]["ri_works"] = {"covered": False} | CONTRADICTED
    facts["people"][1]["ri_works"] = {"covered": False} | VERIFIED
    facts["income"] = [_income("ana", "wages", 3400, hours_per_week=35)]
    trace = _decide(facts, DECEMBER)
    expected = {("receives_tanf", "ana"), ("disqualifications", "ben")}
    assert (trace.outcome, set(_to_verify(trace))) == (W, expected)
    assert len(_to_verify(trace)) == 2


def test_so_can_being_a_student() -> None:
    """None of a student's resources count when that is the only reason."""
    unfit = {"work": {"unfit": False} | VERIFIED}
    assert _decide(_left_aside(enrollment=STUDENT, **unfit), DECEMBER).outcome is P
    facts = _left_aside(enrollment=STUDENT | CONTRADICTED, **unfit)
    trace = _decide(facts, DECEMBER)
    assert trace.outcome is W
    assert ("enrolled_half_time", "ben") in _to_verify(trace)


def test_a_status_left_out_until_it_is_verified_is_left_aside_too() -> None:
    facts = _left_aside(work=WORKS["work"], status=RESIDENT | UNVERIFIED)  # not out of months
    facts["people"][1]["status"]["qualifying_quarters"] = 40
    facts["people"][1]["conditions"] = {"earlier_statuses": []} | VERIFIED
    waits, goes_on = _both_ways(facts)
    assert (waits.outcome, goes_on.outcome) == (W, P)


def test_the_grant_and_the_status_are_both_settled_where_either_is_enough() -> None:
    status = RESIDENT | {"qualifying_quarters": 0}
    asylee = {"earlier_statuses": ["asylee"]} | UNVERIFIED
    facts = _left_aside(
        status=status, conditions=asylee, ri_works={"covered": False} | CONTRADICTED
    )
    trace = _decide(facts, DECEMBER)
    assert trace.outcome is W
    assert set(_to_verify(trace)) == {("receives_tanf", "ben"), ("earlier_statuses", "ben")}


def test_what_is_open_about_a_disability_is_asked_by_its_own_name() -> None:
    facts = _left_aside(status=RESIDENT | {"qualifying_quarters": 0})
    facts["people"][1]["conditions"] = {"earlier_statuses": []} | VERIFIED
    facts["income"].append(_income("ben", "social_security", 100))
    trace = _decide(facts, DECEMBER)
    assert (trace.outcome, _needed(trace)) == (U, [("disability_benefit", "ben")])


NO_DIFFERENCE = "Different information, which makes no difference"
HOME = {"arrangement": "none"}


@pytest.mark.parametrize(
    ("fact", "couple"),
    [
        ("birth_date", lambda: _couple(**WORKS, birth_record=CONTRADICTED)),
        ("living_arrangement", lambda: _couple(**WORKS, place_record=CONTRADICTED)),
        ("arrangement", lambda: _couple(**WORKS, living=HOME | CONTRADICTED)),
        ("lives_together", lambda: _couple(**WORKS, lives_with_record=CONTRADICTED)),
        (
            "eats_together",
            lambda: (
                _couple(**WORKS, living=HOME, eats_with_record=CONTRADICTED) | {"relationships": []}
            ),
        ),
        (
            "relationship",
            lambda: (
                _couple(**WORKS, living=HOME)
                | {"relationships": [_relation("spouse", "ana", "ben") | CONTRADICTED]}
            ),
        ),
    ],
)
def test_nobody_waits_for_what_cannot_change_the_decision(
    fact: str, couple: Callable[[], Raw]
) -> None:
    """Who is in the household, and how old they are, is settled first only if it matters."""
    facts = couple()
    facts["people"][0] |= {"living": HOME} | WORKS
    # With $9,000 a month and no bills they are over the limits, whoever is in the household.
    over = facts | {"income": [_income("ana", "wages", 9000, hours_per_week=40)]}
    trace = _decide(over, DECEMBER)
    assert (trace.outcome, trace.reason_codes()) == (F, ["SNAP-GROSS-OVER", "SNAP-NET-OVER"])
    assert _to_verify(trace) == []
    (noted,) = (n for n in trace.walk() if n.label == NO_DIFFERENCE)
    assert [i.name for i in noted.children[0].inputs] == [f"{fact}[{'ben'}]"]
    # With more than one such fact nobody can say yet.
    two = over | {"people": [over["people"][0] | {"birth_record": CONTRADICTED}, over["people"][1]]}
    assert _decide(two, DECEMBER).outcome is W
    # With Ben's income it matters who is in the household.
    facts["income"] = [_income("ben", "wages", 9000, hours_per_week=40)]
    facts["people"][1]["disqualifications"] = []
    if fact not in ("birth_date", "relationship"):
        waits = _decide(facts, DECEMBER)
        assert (waits.outcome, _to_verify(waits)) == (W, [(fact, "ben")])


def test_grown_children_could_turn_out_to_be_a_spouse() -> None:
    """Parents and grown children can be households of their own. Spouses can't, so with Ben's
    pay Ana would be over the limits (7 CFR 273.1(b)(1)(i))."""
    facts = _couple(**WORKS, living=HOME) | {"purchase_and_prepare_together": [["ana"], ["ben"]]}
    facts["people"][0] |= WORKS | {"living": HOME, "birth_date": "1960-05-01"}
    facts["relationships"] = [_relation("parent", "ana", "ben") | CONTRADICTED]
    facts["income"].append(_income("ben", "wages", 9000, hours_per_week=40))
    trace = _decide(facts, DECEMBER)
    assert (trace.outcome, _to_verify(trace)) == (W, [("relationship", "ben")])


def test_a_relationship_to_someone_elsewhere_is_nothing_to_settle() -> None:
    """Dan lives elsewhere. What matters is only how Ben is related to Ana."""
    facts = _couple(**WORKS, living=HOME) | {"purchase_and_prepare_together": [["ana"], ["ben"]]}
    facts["people"][0] |= WORKS | {"living": HOME, "birth_date": "1960-05-01"}
    facts["people"].append(_person("dan", birth_date="1960-05-01", living=HOME))
    facts["living_together"] = [["dan"], ["ana", "ben"]]
    facts["income"].append(_income("ben", "wages", 9000, hours_per_week=40))
    of_dan = [
        _relation("parent", "dan", "ben") | CONTRADICTED,
        _relation("spouse", "ana", "dan") | CONTRADICTED,
    ]
    facts["relationships"] = [*of_dan, _relation("parent", "ana", "ben") | VERIFIED]
    trace = _decide(facts, DECEMBER)
    assert (trace.outcome, _to_verify(trace), _value(trace, "household")) == (P, [], ["ana"])
    facts["relationships"][2] |= CONTRADICTED
    trace = _decide(facts, DECEMBER)
    assert (trace.outcome, _to_verify(trace)) == (W, [("relationship", "ben")])
    # Sharing meals they are over the limits either way.
    facts["purchase_and_prepare_together"] = [["ana", "ben"]]
    trace = _decide(facts, DECEMBER)
    assert (trace.outcome, _to_verify(trace)) == (F, [])


def test_a_young_couple_could_turn_out_to_be_housemates() -> None:
    """At 17, a parent or someone with parental control keeps them together as well. So only no
    relationship at all would let Ana be a household of her own."""
    facts = _couple(**WORKS, living=HOME, birth_date="2009-05-01")
    facts |= {"purchase_and_prepare_together": [["ana"], ["ben"]]}
    facts["people"][0] |= WORKS | {"living": HOME, "birth_date": "2009-06-01"}
    facts["relationships"][0] |= CONTRADICTED
    facts["income"].append(_income("ben", "wages", 9000, hours_per_week=40))
    trace = _decide(facts, DECEMBER)
    assert (trace.outcome, _to_verify(trace)) == (W, [("relationship", "ben")])


def test_what_is_settled_about_one_relationship_leaves_the_others_alone() -> None:
    """Ana and Ben are a couple who eat apart. Whichever way it turns out whose child Kim is, the
    three of them share meals with one or the other."""
    people = [_person(id, **WORKS, living=HOME) for id in ("ana", "ben")]
    kim = _person("kim", birth_date="2018-03-03", living=HOME)
    facts = _case(
        *people,
        kim,
        purchase_and_prepare_together=[["ana", "kim"], ["ben"]],
        relationships=[
            _relation("parent", "ana", "kim") | VERIFIED,
            _relation("parent", "ben", "kim") | CONTRADICTED,
            _relation("spouse", "ana", "ben") | VERIFIED,
        ],
        energy_assistance={"received": False},
    )
    trace = _decide(facts, DECEMBER)
    assert (trace.outcome, _value(trace, "household")) == (P, ["ana", "ben", "kim"])
    (noted,) = (n for n in trace.walk() if n.label == NO_DIFFERENCE)
    assert [(i.name, i.value) for i in noted.children[0].inputs] == [("relationship[kim]", "child")]


def test_a_permanent_resident_could_turn_out_to_be_old_enough() -> None:
    """Someone who lived here lawfully and was 65 on August 22, 1996 needs no other condition
    (8 U.S.C. 1612(a)(2)(I))."""
    here = {"lawfully_residing_on_august_22_1996": True, "earlier_statuses": []} | VERIFIED
    resident = {
        "status": RESIDENT | {"qualifying_quarters": 0},
        "conditions": here,
        "birth_date": "1970-05-01",
        "benefits": [{"benefit": "none"} | VERIFIED],
    }
    facts = _alone(**WORKS, **resident)
    assert _decide(facts, DECEMBER).outcome is F
    facts["people"][0]["birth_record"] = CONTRADICTED
    trace = _decide(facts, DECEMBER)
    assert (trace.outcome, _to_verify(trace)) == (W, [("birth_date", "ana")])
    facts["people"][0] |= {"birth_date": "1930-05-01", "birth_record": VERIFIED}
    assert _decide(facts, DECEMBER).outcome is P


def test_what_else_is_open_is_listed_with_what_comes_first() -> None:
    facts = _couple(**WORKS, birth_record=CONTRADICTED)
    facts["income"][0] |= UNVERIFIED
    trace = _decide(facts, DECEMBER)
    assert (trace.outcome, _to_verify(trace)) == (W, [("birth_date", "ben"), ("income", "ana")])


@pytest.mark.parametrize("together", [True, False])
def test_what_comes_first_is_shown_as_it_was_reported(together: bool) -> None:
    doubted = {"lives_with_record": CONTRADICTED, "eats_with_record": CONTRADICTED}
    facts = _couple(**WORKS, living=HOME | CONTRADICTED, **doubted) | {"relationships": []}
    if not together:
        facts["purchase_and_prepare_together"] = [["ana"], ["ben"]]
    trace = _decide(facts, DECEMBER)
    step = next(n for n in trace.walk() if n.label == "Another source has different information")
    assert {i.name: i.value for i in step.inputs} == {
        "lives_together[ben]": True,
        "arrangement[ben]": "none",
        "eats_together[ben]": together,
    }


def _ways(
    fact: str, facts: Raw, applied: date, month: date | None = None
) -> list[SnapEligibilityFacts]:
    """Every way one open fact about Ben is tried. All that is asked of the context is the dates."""
    dates = {
        RelevantDate.APPLICATION_DATE: applied,
        RelevantDate.BENEFIT_MONTH: month or applied.replace(day=1),
    }
    context = cast(RuleContext, SimpleNamespace(date=dates.__getitem__))
    subject = SnapEligibilityFacts.model_validate(facts)
    return list(_ways_to_turn_out(context, subject, f"{fact}[ben]"))


def test_every_age_is_tried_with_a_birthday_on_each_day_that_matters() -> None:
    """The rules read ages on the first day of the month, the day of application and the last."""
    applied = date(2026, 12, 10)
    facts = _couple(birth_record=CONTRADICTED)
    first, *others = [way.people[1].birth_date for way in _ways("birth_date", facts, applied)]
    assert first == date(1990, 5, 1)  # as reported
    days = [date(2026, 12, 1), applied, date(2026, 12, 31)]
    born = {day.replace(year=2026 - age) for age in (*range(67), 100) for day in days}
    assert set(others) == {day for day in born if day <= applied}


def test_for_a_later_month_every_age_in_that_month_is_tried() -> None:
    month = date(2027, 2, 1)
    facts = _couple(birth_record=CONTRADICTED)
    ways = _ways("birth_date", facts, date(2026, 12, 10), month)
    days = [month, date(2027, 2, 28)]
    born = {day.replace(year=2027 - age) for age in (*range(67), 100) for day in days}
    assert {way.people[1].birth_date for way in ways[1:]} == {day for day in born if day <= month}


def test_every_arrangement_and_place_is_tried() -> None:
    facts = _couple(living=HOME | CONTRADICTED, place_record=CONTRADICTED)
    ways = [way.people[1].living for way in _ways("arrangement", facts, DECEMBER)]
    tried = {
        (w.arrangement, w.pays_reasonable_board, w.joins_household, w.place) for w in ways if w
    }
    places = (None, "home", "institution", "exempt_facility")
    yes_or_no = (True, False)
    everything = set(product(Arrangement, yes_or_no, yes_or_no, places))
    assert tried == everything | {(Arrangement.NONE, None, None, None)}  # or as reported
    at = [way.people[1] for way in _ways("living_arrangement", facts, DECEMBER)]
    assert {p.living_arrangement for p in at} == set(PLACES)
    assert {p.living.place for p in at if p.living} == {None, "exempt_facility"}


def test_what_was_reported_comes_first_and_the_rest_of_it_stays() -> None:
    def tried(fact: str, **living: Any) -> list[ReportedLiving]:
        how = {"arrangement": "boarder", "pays_reasonable_board": True} | living
        facts = _couple(living=how | CONTRADICTED, place_record=CONTRADICTED)
        ways = [way.people[1].living for way in _ways(fact, facts, DECEMBER)]
        return [living for living in ways if living]

    assert tried("arrangement")[0].arrangement is Arrangement.BOARDER
    # Another address doesn't make someone anything else than a boarder.
    assert {w.arrangement for w in tried("living_arrangement")} == {Arrangement.BOARDER}
    # Nor does it change what kind of place they said it is.
    assert {w.place for w in tried("living_arrangement", place="home")} == {"home"}


def test_someone_can_turn_out_to_live_there_if_no_home_is_on_record() -> None:
    facts = _couple() | {"living_together": [["ben"]]}
    homes = [way.living_together for way in _ways("lives_together", facts, DECEMBER)]
    assert homes == [[["ben"]], [[]]]


def test_the_trace_names_the_record_an_age_comes_from() -> None:
    record = uuid.UUID(int=1)
    trace = _decide(_couple(birth_record=VERIFIED | {"fact_id": str(record)}), DECEMBER)
    dates = [
        source
        for node in trace.walk()
        for used in node.inputs
        for source in (used, *used.derived_from)
        if source.name == "birth_date[ben]"
    ]
    assert {d.fact_id for d in dates} == {record}


def test_every_relationship_is_tried_in_both_directions() -> None:
    facts = _couple()
    facts["relationships"] = [_relation("parent", "ana", "ben") | CONTRADICTED]
    ways = _ways("relationship", facts, DECEMBER)
    tried = [[(r.kind, r.a, r.b) for r in way.relationships] for way in ways]
    pairs = (("ana", "ben"), ("ben", "ana"))
    ties = [[(kind, *pair)] for kind in ("spouse", "parent", "parental_control") for pair in pairs]
    assert tried == [[("parent", "ana", "ben")], [], *ties]


def test_an_age_in_doubt_holds_up_an_approval_only_if_another_age_changes_it() -> None:
    working = WORKS | {"birth_record": CONTRADICTED}
    facts = _alone(**working, Income=[_income("ana", "wages", 1500, hours_per_week=35)])
    trace = _decide(facts, DECEMBER)
    settled = [_decide(_at(facts, year), DECEMBER) for year in range(1930, 2026, 5)]
    assert trace.outcome is P
    assert all((s.outcome, _benefit(s)) == (P, _benefit(trace)) for s in settled)
    # With this rent the amount turns on it: from 60 on, shelter costs count without a limit.
    facts["expenses"] = [_rent(1600)]
    waits = _decide(facts, DECEMBER)
    assert (waits.outcome, _to_verify(waits)) == (W, [("birth_date", "ana")])
    amounts = {
        _value(_decide(_at(facts, year), DECEMBER), "monthly_allotment") for year in (1960, 1990)
    }
    assert len(amounts) == 2


def _at(facts: Raw, year: int) -> Raw:
    """The same application, with Ana born in ``year`` and that settled."""
    ana = facts["people"][0] | {"birth_date": f"{year}-05-01", "birth_record": VERIFIED}
    return facts | {"people": [ana, *facts["people"][1:]]}


def test_different_information_does_not_slow_down_expedited_service() -> None:
    """7 CFR 273.2(i)(4)(i)(B). As reported Ben is out and his wages count for her in part. While
    nobody holds that against him they count in full, but the screening goes by what they said."""
    wages = [_income("ben", "wages", 1200, hours_per_week=10)]
    student = {"enrollment": STUDENT | CONTRADICTED, "work": {"unfit": False} | VERIFIED}
    facts = _couple(**student) | {"income": wages, "expenses": [_rent(900)]}
    facts["people"][0] |= WORKS
    trace = _decide(facts, DECEMBER)
    assert trace.outcome is W
    assert (_value(trace, "expedited"), _value(trace, "benefits_due_by")) == (
        True,
        date(2026, 12, 8),
    )
    assert any(n.label == "Expedited service, by what was reported" for n in trace.walk())
    facts["people"][1]["enrollment"] = NOT_ENROLLED | VERIFIED
    assert _value(_decide(facts, DECEMBER), "expedited") is False


# -- the input ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "broken",
    [
        {"people": [_person("ana"), _person("ana")]},
        {"income": [_income("zed", "wages", 1)]},
        {"expenses": [_rent(1, paid_by="zed")]},
        {"resources": [_owned("cash", 1, "zed")]},
        {"people": [_person("ana", enrollment={"enrollment": "full_time"})]},
        {
            "people": [
                _person("ana", enrollment={"enrollment": "not_enrolled", "level": "secondary"})
            ]
        },
    ],
)
def test_facts_about_nobody_on_the_application_are_rejected(broken: Raw) -> None:
    with pytest.raises(ValidationError):
        SnapEligibilityFacts.model_validate(_case(_person("ana")) | broken)


def test_the_facts_about_a_member_are_about_one_person() -> None:
    about = {
        "immigration": {"status": "citizen"},
        "student": {"age": 30, "enrolled_half_time": False},
        "work": {"age": 30},
        "work_sanction": {},
    }

    def facts(**persons: str) -> SnapMemberFacts:
        people = {"immigration": "ana", "student": "ana", "work": "ana", "work_sanction": "ana"}
        people |= persons
        parts = {name: about[name] | {"person": people[name]} for name in about}
        return SnapMemberFacts.model_validate({"disqualifications": [], "ssn": "provided"} | parts)

    assert facts().work.person == "ana"
    for name in about:
        with pytest.raises(ValidationError, match="about one person"):
            facts(**{name: "ben"})


# -- what holds for any application --------------------------------------------------------

maybe = st.one_of(st.none(), st.booleans())
verifications = st.sampled_from(["verified", "unverified", "pending", "discrepant"])
BIRTHS = ["1950-03-01", "1966-11-20", "1975-06-15", "1990-05-01", "2004-02-02", "2010-01-01"]
BIRTHS += ["2014-08-08", "2021-09-09"]


def _optional(strategy: st.SearchStrategy[Any]) -> st.SearchStrategy[Any]:
    return st.one_of(st.none(), strategy)


def _mostly(usual: Any, *others: st.SearchStrategy[Any]) -> st.SearchStrategy[Any]:
    """``usual`` two times out of three, so that ordinary households come up often."""
    return st.integers(0, 2).flatmap(lambda n: st.one_of(*others) if n == 2 else st.just(usual))


recorded = st.fixed_dictionaries({"verification": verifications})
# For the many records that matter only if another source contradicts them.
mostly_verified = _mostly("verified", verifications)

statuses = st.one_of(
    st.just({"status": "us_citizen"}),
    st.fixed_dictionaries(
        {"status": st.sampled_from(sorted(STATUSES)), "verification": verifications},
        optional={
            "granted_on": st.sampled_from(["2015-01-01", "2024-01-01"]),
            "prior_status": st.sampled_from(["refugee", "parolee"]),
            "qualifying_quarters": st.sampled_from([0, 40]),
        },
    ),
    # A permanent resident whose conditions decide it.
    st.fixed_dictionaries(
        {
            "status": st.just("lawful_permanent_resident"),
            "granted_on": st.just("2024-01-01"),
            "qualifying_quarters": st.sampled_from([None, 0]),
            "verification": st.sampled_from(["verified", "unverified"]),
        }
    ),
)
conditions = st.fixed_dictionaries(
    {"verification": verifications},
    optional={
        "earlier_statuses": st.sampled_from([["asylee"], ["parolee"]]),
        "military_connection": st.booleans(),
        "qualified_since": st.just("2019-01-01"),
    },
)
enrollments = st.one_of(
    st.fixed_dictionaries({"enrollment": st.just("not_enrolled"), "verification": mostly_verified}),
    st.fixed_dictionaries(
        {
            "level": st.sampled_from(["secondary", "post_secondary"]),
            "enrollment": st.sampled_from(["less_than_half_time", "half_time", "full_time"]),
            "verification": mostly_verified,
        },
        optional={
            "work_study": st.booleans(),
            "on_the_job_training": st.booleans(),
            "training_program_placement": st.booleans(),
            "adequate_child_care": st.booleans(),
        },
    ),
)
answers_on_work = st.fixed_dictionaries(
    {"verification": verifications},
    optional={
        "unfit": st.booleans(),
        "complying_with_ri_works": st.booleans(),
        "cares_for_incapacitated": st.booleans(),
        "unemployment_claim": st.booleans(),
        "other_exemption": st.booleans(),
        "weekly_hours": st.sampled_from([0, 12, 25]),
        "unpaid_hours": st.sampled_from([0, 10]),
        "program_hours": st.sampled_from([0, 10]),
        "workfare": st.booleans(),
        "indian": st.booleans(),
        "waived_area": st.booleans(),
        "countable_months": st.sampled_from([[], ["2026-09-01", "2026-10-01", "2026-11-01"]]),
        "worked_80_hours_in_30_days": st.booleans(),
        "lost_regaining_work": st.booleans(),
    },
)
# Often out of months but for one or two of the answers, so that each of them decides something.
few = st.dictionaries(
    st.sampled_from(["unfit", "workfare", "indian", "waived_area", "worked_80_hours_in_30_days"]),
    maybe,
    max_size=2,
)
hours = st.fixed_dictionaries(
    {
        "weekly_hours": st.sampled_from([0, 12, 25]),
        "unpaid_hours": st.sampled_from([None, 0, 8]),
        "program_hours": st.sampled_from([None, 0, 10, 25]),
        "countable_months": st.sampled_from([None, OUT_OF_MONTHS["countable_months"]]),
        "verification": verifications,
    }
)
works = st.one_of(answers_on_work, st.builds(lambda a, b: OUT_OF_MONTHS | a | b, hours, few))


PAID = ["wages", "tips", "self_employment", "ssi", "tanf", "unemployment", "social_security"]
livings = st.fixed_dictionaries(
    {
        "arrangement": st.sampled_from(["none", "roomer", "boarder", "foster"]),
        "verification": mostly_verified,
    },
    optional={
        "pays_reasonable_board": st.booleans(),
        "joins_household": st.booleans(),
        "place": st.sampled_from(sorted(FACILITIES)),
    },
)


coverages = st.fixed_dictionaries({"covered": st.booleans(), "verification": verifications})


@st.composite
def _people(draw: st.DrawFn, id: str) -> Raw:
    person: Raw = {
        "id": id,
        "birth_date": draw(_mostly("1990-05-01", st.sampled_from([*BIRTHS, None]))),
        "status": draw(_mostly({"status": "us_citizen"}, _optional(statuses))),
        "conditions": draw(_optional(conditions)),
        "living_arrangement": draw(
            _mostly("private_residence", _optional(st.sampled_from(sorted(LivingArrangement))))
        ),
        "living": draw(_mostly({"arrangement": "none"}, _optional(livings))),
        "ssn": draw(
            _mostly(
                "provided",
                _optional(st.sampled_from(["provided", "applied", "good_cause", "refused"])),
            )
        ),
        "disqualifications": draw(
            _mostly([], _optional(st.lists(st.sampled_from(KINDS), min_size=1, unique=True)))
        ),
        "enrollment": draw(_mostly({"enrollment": "not_enrolled"}, _optional(enrollments))),
        "work": draw(_optional(works)),
        "pregnant": draw(maybe),
        "ri_works": draw(_optional(coverages)),
    }
    for kind in ("birth", "place", "lives_with", "eats_with", "pregnancy"):
        person[f"{kind}_record"] = draw(_mostly(None, recorded))
    if person["ssn"] not in (None, "provided"):
        person["ssn_record"] = {"verification": draw(verifications)}
    checked = person["disqualifications"]  # what a check brought matters most if that is anything
    if checked or (checked == [] and draw(_mostly(False, st.booleans()))):
        person["disqualification_record"] = {"verification": draw(verifications)}
    if draw(_mostly(False, st.just(True))):
        person["findings"] = [{"determined_by": draw(st.sampled_from(["ssa", "self_reported"]))}]
    if draw(_mostly(False, st.just(True))):
        benefit = draw(st.sampled_from(["none", "railroad_disability"]))
        person["benefits"] = [{"benefit": benefit, "verification": draw(verifications)}]
    return person


CIRCUMSTANCES = ("tanf_funded_service", "farmworker", "destitute", "average_expenses")


@st.composite
def applications(draw: st.DrawFn) -> Raw:
    ids = ["ana", "ben", "kim"][: draw(st.integers(1, 3))]
    record = iter(range(1, 100))

    def fact() -> Raw:
        number = next(record)
        return {
            "fact_id": f"00000000-0000-4000-8000-{number:012d}",
            "verification": draw(verifications),
        }

    someone = st.sampled_from(ids)
    frequencies = st.sampled_from(["hourly", "weekly", "monthly", "annually"])
    income = [
        {
            "person": draw(someone),
            "type": draw(st.sampled_from(PAID)),
            "amount": draw(st.sampled_from([0, 15, 300, 1200, 3000])),
            "frequency": draw(frequencies),
            "hours_per_week": draw(st.sampled_from([None, 10, 20, 30])),
            "hours_record": fact() if draw(st.booleans()) else None,
            "business_expenses": draw(st.sampled_from([None, 0, 100])),
        }
        | fact()
        for _ in range(draw(st.integers(0, 2)))
    ]
    expenses = [
        {
            "type": draw(
                st.sampled_from(["rent", "heating_cooling", "medical", "other_utility", "electric"])
            ),
            "amount": draw(st.sampled_from([0, 80, 900])),
            "frequency": draw(st.sampled_from(["monthly", "annually", "one_time"])),
            "paid_by": draw(someone),
        }
        | fact()
        for _ in range(draw(st.integers(0, 2)))
    ]
    resources = [
        {
            "type": draw(st.sampled_from(["savings", "vehicle", "trust", "home"])),
            "value": draw(st.sampled_from([50, 2500, 8000])),
            "owners": [
                {"person": draw(someone), "share": draw(st.sampled_from(["0.5", "1"]))} | fact()
            ],
        }
        | fact()
        for _ in range(draw(st.integers(0, 2)))
    ]
    relationships = []
    if len(ids) > 1 and draw(st.booleans()):
        relationships.append({"kind": "spouse", "a": "ana", "b": "ben"})
    if len(ids) > 2 and draw(st.booleans()):
        relationships.append({"kind": "parent", "a": draw(st.sampled_from(ids[:2])), "b": "kim"})
    for relationship in relationships:
        relationship["verification"] = draw(mostly_verified)
    circumstances = {name: draw(maybe) for name in CIRCUMSTANCES}
    circumstances["verification"] = draw(mostly_verified)
    facts = {
        "applicant": "ana",
        "people": [draw(_people(i)) for i in ids],
        "relationships": relationships,
        "living_together": [ids],
        "purchase_and_prepare_together": [draw(st.sampled_from([ids, ids[:1]]))],
        "income": income,
        "expenses": expenses,
        "resources": resources,
        "circumstances": circumstances,
        "heating_or_cooling": draw(
            _optional(
                st.fixed_dictionaries({"billed": st.booleans(), "verification": verifications})
            )
        ),
        "energy_assistance": draw(
            _optional(
                st.fixed_dictionaries({"received": st.booleans(), "verification": verifications})
            )
        ),
        "leave_out_unverified": draw(st.booleans()),
    }
    return copy.deepcopy(facts)  # what is drawn is shared between examples, and tests change it


applied_on = st.sampled_from([date(2026, 11, 2), date(2026, 12, 1), date(2027, 3, 20)])


@settings(max_examples=300)
@given(applications(), applied_on)
def test_an_open_decision_always_says_what_it_waits_for(facts: Raw, applied: date) -> None:
    trace = _decide(facts, applied)
    needed, to_verify = _value(trace, "facts_needed"), _value(trace, "facts_to_verify")
    assert {f["fact"] for f in needed + to_verify} <= set(FACTS)
    if trace.outcome is U:
        assert needed
    elif trace.outcome is W:
        assert to_verify
        assert {f["fact"] for f in needed} <= {"destitute_migrant", "identity"}
    else:
        if trace.outcome is F or not facts["leave_out_unverified"]:
            assert to_verify == []
        assert {f["fact"] for f in needed} <= (
            {"destitute_migrant"} if trace.outcome is P else set()
        )
    assert len({json.dumps(f) for f in needed}) == len(needed)  # each is asked once
    json.dumps(trace.to_dict())  # it can be stored


@pytest.mark.slow(seconds=11)
@settings(max_examples=300)
@given(applications(), applied_on)
def test_a_household_is_told_what_it_gets_with_and_without_what_is_not_verified(
    facts: Raw, applied: date
) -> None:
    waits, goes_on = (
        _decide(facts | {"leave_out_unverified": choice}, applied) for choice in (False, True)
    )
    amount = "monthly_allotment"
    if waits.outcome in (P, F):  # there is nothing to choose
        assert (goes_on.outcome, _value(goes_on, amount)) == (waits.outcome, _value(waits, amount))
        assert (_to_verify(waits), _to_verify(goes_on)) == ([], [])
    else:
        without = _value(waits, "monthly_allotment_without_unverified")
        assert goes_on.outcome is not F  # it would be denied something it may be able to show
        assert (goes_on.outcome is P) == (without is not None)
        if goes_on.outcome is P:
            assert _value(goes_on, amount) == without
            listed, all_listed = _to_verify(waits), _to_verify(goes_on)
            # Once a disqualification is verified it would not be more, so that isn't promised.
            others = {fact for fact, _ in listed} - {"disqualifications"}
            promised = _value(waits, amount) if others else None
            assert _value(goes_on, "monthly_allotment_if_verified") == promised
            more = [fact for fact in all_listed if fact not in listed]
            assert (sorted(all_listed), listed != []) == (sorted(listed + more), True)
            if more:  # without the disability its word is not enough for its bills
                assert {fact for fact, _ in more} <= {"expense", "heating_or_cooling_billed"}
                assert {"disability_benefit", "disability_finding"} & {fact for fact, _ in listed}
    if waits.outcome is W:
        shown = copy.deepcopy(facts)
        contradicted = any(r.get("verification") == "discrepant" for r in _records(shown))
        for person in shown["people"]:  # no disqualification turns out to be theirs
            if (person.get("disqualification_record") or VERIFIED) != VERIFIED:
                person["disqualifications"] = []
        _verify_everything(shown)
        settled = _decide(shown, applied)
        assert settled.outcome in (P, F)  # everything was answered
        # What another source contradicts is taken in the household's favor until it is settled.
        if settled.outcome is P and not contradicted:
            assert _value(settled, amount) == _value(waits, amount)


@pytest.mark.slow(seconds=19)
@settings(max_examples=600)
@given(applications(), applied_on, st.data())
def test_the_bill_that_needs_no_proof_is_one_of_the_elderly_simplified_project(
    facts: Raw, applied: date, data: st.DataObject
) -> None:
    """The assessment and the certification period have to agree on who is in it."""
    record = "00000000-0000-4000-8000-000000000099"
    bill = _rent(90, type="heating_cooling", fact_id=record)
    facts["expenses"].append(bill)
    _settle(facts, applied, lambda: data.draw(st.booleans()), all_verified=True)
    bill["verification"] = "unverified"
    trace = _decide(facts, applied)
    kind = _value(trace, "certification_type")
    event(f"{trace.outcome}, {kind}")
    if trace.outcome is F:
        return
    read = [i for n in trace.walk() for i in n.inputs if i.name == "expense"]
    about_it = {i.verify for i in read if str(i.fact_id) == record}
    if (_value(trace, "member_roles") or {}).get("ana") == "nonmember":  # a student
        assert about_it == set()
    else:
        assert about_it == {kind != "esap"}


# Something on record that goes against the household, about one of them or about all. Another
# source contradicts it.
AGAINST_ONE: dict[str, Raw] = {
    "status": {"status": {"status": "refugee"} | CONTRADICTED},
    "student": {"enrollment": STUDENT | CONTRADICTED},
    "out of months": _out(**CONTRADICTED),
    "boarder": {"living": {"arrangement": "boarder", "pays_reasonable_board": True} | CONTRADICTED},
    "in an institution": {
        "living_arrangement": "nursing_facility",
        "place_record": CONTRADICTED,
    },
    "not covered by the grant": {"ri_works": {"covered": False} | CONTRADICTED},
    "not included, and nobody asked": {"living": {"arrangement": "foster"}},
}
AGAINST_ALL: dict[str, Callable[[], Raw]] = {
    "no service": lambda: {"circumstances": SERVICE["no"] | CONTRADICTED},
    "savings": lambda: {"resources": [_owned("savings", 9000, **CONTRADICTED)]},
    "savings of theirs": lambda: {
        "resources": [_owned("savings", 9000, owners=[{"person": "ana"} | CONTRADICTED])]
    },
}


@st.composite
def _with_bills_to_verify(draw: st.DrawFn) -> tuple[Raw, Raw]:
    """One or three people near the net income limit. Their bills are open, and sometimes
    something that goes against them. Another source can contradict any bill, and then even rent
    has to be verified. Returns the application, and the same one once everything but the bills
    is settled in their favor."""
    verification = st.sampled_from(["verified", "unverified", "unverified", "discrepant"])
    people = [_person("ana", birth_date=draw(st.sampled_from(["1990-05-01", "1956-01-15"])))]
    if draw(st.booleans()):
        people += [_person("ben", **WORKS), _person("kim", birth_date="2018-03-03")]
    kinds = ["medical", "child_support_paid", "heating_cooling", "electric", "rent"]
    expenses = [
        _rent(
            draw(st.sampled_from([60, 250, 1200])),
            type=draw(st.sampled_from(kinds)),
            fact_id=f"00000000-0000-4000-8000-{n:012d}",
            verification=draw(verification),
        )
        for n in range(draw(st.integers(1, 3)))
    ]
    said = st.fixed_dictionaries({"verification": verification})
    income = draw(st.sampled_from([1500, 1750, 2000, 2450, 2800, 3400, 4200]))
    against = draw(_mostly(None, st.sampled_from([*AGAINST_ONE, *AGAINST_ALL])))
    service = against == "no service" or draw(st.booleans())
    grant = []
    if against == "not covered by the grant":  # one that could cover everybody
        grant = [_income("ana", "tanf", 150)]
        people = [p | {"ri_works": {"covered": True} | VERIFIED} for p in people]
    settled = _case(
        *people,
        income=[_income("ana", draw(st.sampled_from(["wages", "unemployment"])), income), *grant],
        expenses=expenses,
        circumstances={"farmworker": False, "tanf_funded_service": service},
        energy_assistance=draw(said) | {"received": draw(st.booleans())},
        heating_or_cooling=draw(said) | {"billed": draw(st.booleans())},
    )
    if against is None:
        return settled, settled
    if against in AGAINST_ALL:
        return settled | AGAINST_ALL[against](), settled
    if against == "not included, and nobody asked":
        if len(people) == 1:  # nobody could ask for it
            return settled, settled
        someone = "ben"
    else:
        someone = draw(st.sampled_from([p["id"] for p in people if p["id"] != "kim"]))
    doubted = [p | AGAINST_ONE[against] if p["id"] == someone else p for p in people]
    return settled | {"people": doubted}, settled


@pytest.mark.slow(seconds=77)
@settings(max_examples=800)
@given(_with_bills_to_verify())
def test_a_household_is_denied_only_if_no_proof_could_help(application: tuple[Raw, Raw]) -> None:
    """Every way to prove some of the bills and not the rest is decided one by one. What else
    another source contradicts turns out in their favor."""
    facts, settled = application
    trace = _decide(facts, DECEMBER)
    event(str(trace.outcome))
    records = [*facts["expenses"], facts["energy_assistance"], facts["heating_or_cooling"]]
    claims = [r for r in records if r["verification"] != "verified"]
    contradicted = facts is not settled or any(r["verification"] == "discrepant" for r in claims)
    proved = []
    for ways in itertools.product(*(["verified", r["verification"]] for r in claims)):
        for claim, verification in zip(claims, ways, strict=True):
            claim["verification"] = verification
        proved.append(_decide(settled | {"leave_out_unverified": True}, DECEMBER).outcome)
    if trace.outcome is F:
        assert P not in proved
    # What is contradicted is settled first, and with the utility allowance in play it can wait
    # for proof that changes nothing.
    if trace.outcome is W and not contradicted:
        allowance = {"heating_or_cooling_billed", "energy_assistance_received"}
        heat = any(c.get("type") == "heating_cooling" for c in claims)
        if not heat and not allowance & {fact for fact, _ in _to_verify(trace)}:
            assert P in proved


# An answer to each question about someone that lets them take part, if one does.
IN_FAVOR: dict[str, Raw] = {
    "status": {"status": "us_citizen"},
    "conditions": {"military_connection": True, "earlier_statuses": ["asylee"]} | VERIFIED,
    "enrollment": {"enrollment": "not_enrolled"},
    "work": {
        **dict.fromkeys(("unfit", "complying_with_ri_works", "cares_for_incapacitated"), True),
        **dict.fromkeys(("unemployment_claim", "other_exemption", "workfare", "indian"), True),
        **dict.fromkeys(("waived_area", "worked_80_hours_in_30_days"), True),
        "lost_regaining_work": True,
        "unpaid_hours": 30,
        "program_hours": 30,
        "countable_months": [],
    },
}


def _say_yes(person: Raw) -> None:
    """Answer whatever nobody has asked about ``person`` in their favor."""
    given = {name: dict(person[name] or {}) for name in IN_FAVOR}
    for name, answers in IN_FAVOR.items():
        if person[name] is None:
            person[name] = answers | VERIFIED
    person["work"] = IN_FAVOR["work"] | {k: v for k, v in person["work"].items() if v is not None}
    if given["status"]:
        details = {"qualifying_quarters": 40, "granted_on": "2015-01-01"}
        person["status"] = details | given["status"]
    if given["enrollment"]:
        studies = ("work_study", "on_the_job_training", "training_program_placement")
        person["enrollment"] = dict.fromkeys(studies, True) | given["enrollment"]
    for name, answer in (("ssn", "provided"), ("disqualifications", []), ("pregnant", True)):
        if person[name] is None:
            person[name] = answer
    if person.get("findings") and not person.get("benefits"):
        person["benefits"] = [{"benefit": "social_security_disability"} | VERIFIED]


# With these, it makes a difference whether Ben is disabled.
DEAR = [_rent(1800), _rent(135, type="medical", for_person="ben", **VERIFIED)]
bills = st.sampled_from([DEAR, []])


# The records behind what everything else about the people in the home rests on.
AT_HOME = ("birth_record", "place_record", "lives_with_record", "eats_with_record")


def _all_but(ben: Raw, bills: list[Raw], left_out: bool = False) -> Raw:
    """With everything else settled, so that it is Ben's answers that decide it."""
    settled = {
        name: _person("ben")[name] for name in ("birth_date", "living_arrangement", "living")
    }
    settled |= dict.fromkeys(AT_HOME)
    facts = _couple() | {
        "income": [_income("ana", "wages", 1600, hours_per_week=30)],
        "expenses": bills,
        "leave_out_unverified": left_out,
    }
    facts["people"][1] = ben | settled
    return facts


@pytest.mark.slow(seconds=16)
@settings(max_examples=600)
@given(_people("ben"), bills, st.booleans())
def test_no_answer_in_their_favor_would_have_changed_a_decision(
    ben: Raw, bills: list[Raw], left_out: bool
) -> None:
    facts = _all_but(ben, bills, left_out)
    before = _decide(facts, DECEMBER)
    _say_yes(facts["people"][1])
    told = _decide(facts, DECEMBER)
    if _value(before, "ineligible_members"):
        assert list(_value(told, "ineligible_members")) == ["ben"]
    if before.outcome is P:
        assert told.outcome is P
        for name in ("ineligible_members", "monthly_allotment", "certification_end"):
            assert _value(told, name) == _value(before, name), name


@st.composite
def _with_little(draw: st.DrawFn) -> Raw:
    """One or two people about whom everything is on record, with so little money that any answer
    about the household as a whole can change its benefit."""
    yes_or_no = st.booleans()
    births = st.sampled_from(["1990-05-01", "1950-01-01"])
    settled = {"living": {"arrangement": "none", "place": "home"}}
    settled |= {"benefits": [{"benefit": "none"} | VERIFIED]}
    ids = ["ana", "ben"][: draw(st.integers(1, 2))]
    facts = _case(*(_person(id, birth_date=draw(births), **settled) for id in ids))
    if draw(yes_or_no):
        facts["people"][0]["living_arrangement"] = "homeless"
    someone = st.sampled_from(ids)
    facts["income"] = [
        _income(
            draw(someone),
            draw(st.sampled_from(["wages", "self_employment", "social_security"])),
            draw(st.sampled_from([0, 100, 400, 900])),
            hours_per_week=draw(st.sampled_from([10, 30])),
            business_expenses=draw(st.sampled_from([0, 50])),
        )
        for _ in range(draw(st.integers(0, 2)))
    ]
    bills = ["rent", "heating_cooling", "electric", "water_sewer", "telephone", "medical"]
    average = draw(yes_or_no)  # if they don't want that, a yearly bill needs a monthly amount
    facts["expenses"] = [
        _rent(
            draw(st.sampled_from([9, 60, 150, 400])),
            draw(someone),
            type=draw(st.sampled_from(bills)),
            frequency=draw(st.sampled_from(["monthly", "annually"] if average else ["monthly"])),
            for_person=draw(someone),
            **VERIFIED,
        )
        for _ in range(draw(st.integers(0, 3)))
    ]
    facts["circumstances"] |= {
        "tanf_funded_service": draw(yes_or_no),
        "average_expenses": average,
    }
    facts["heating_or_cooling"] = {"billed": draw(yes_or_no)} | VERIFIED
    facts["energy_assistance"] = {"received": draw(yes_or_no)} | VERIFIED
    return facts


@settings(max_examples=600)
@given(_with_little(), st.data())
def test_forgetting_an_answer_about_the_household_never_changes_a_decision(
    facts: Raw, data: st.DataObject
) -> None:
    decided = _decide(facts)
    assert decided.outcome in (P, F)
    answers = [(facts["people"][0], "living_arrangement")]
    answers += [(facts["circumstances"], name) for name in facts["circumstances"]]
    answers += [(facts, "heating_or_cooling"), (facts, "energy_assistance")]
    answers += [
        (i, name) for i in facts["income"] for name in ("hours_per_week", "business_expenses")
    ]
    answers += [(bill, "for_person") for bill in facts["expenses"]]
    where, name = data.draw(st.sampled_from(answers))
    where[name] = None
    asked = _decide(facts)
    if asked.outcome is U:
        return
    result = ("monthly_allotment", "initial_month_allotment", "certification_end", "net_income")
    assert asked.outcome is decided.outcome
    assert [_value(asked, n) for n in result] == [_value(decided, n) for n in result]


def _corrects(person: Raw, name: str) -> bool:
    """Whether this answer corrects what the rest of the record says about where they live: what
    was found out about a place outweighs the address, and an address outweighs that a member
    lives with the applicant. Without a correction, what it corrected counts again."""
    address, found = person["living_arrangement"], (person["living"] or {}).get("place")
    with_applicant = None if person["id"] == "ana" else Institution.NONE
    says = PLACES.get(LivingArrangement(address)) if address else with_applicant
    if name == "living":
        return bool(found and says) and FACILITIES[found] is not says
    if name == "living_arrangement":
        return not found and with_applicant is not None and says is not with_applicant
    return False


def _without(facts: Raw, draw: Callable[[st.SearchStrategy[Any]], Any]) -> Raw:
    """The same application with one answer forgotten."""
    facts = copy.deepcopy(facts)
    person = draw(st.sampled_from(facts["people"]))
    names = ["birth_date", "status", "conditions", "living_arrangement", "living"]
    ssi = {i["person"] for i in facts["income"] if i["type"] == "ssi"}
    assisted = person["id"] in ssi or (person["ri_works"] or {}).get("covered")
    if not (person["ssn"] == "refused" and assisted):
        names.append("ssn")  # unless their number is taken as given if they never refused it
    places: list[tuple[Raw, str]] = [(person, name) for name in names]
    places += [(person, n) for n in ("disqualifications", "enrollment", "work", "pregnant")]
    places += [(person["work"], name) for name in person["work"] or {} if name != "verification"]
    places += [(facts["circumstances"], name) for name in CIRCUMSTANCES]
    if "joins_household" in (person["living"] or {}):
        places += [(person["living"], "joins_household")]
    places += [(facts, "energy_assistance"), (facts, "heating_or_cooling")]
    if any(i["type"] == "tanf" and i["amount"] for i in facts["income"]):
        places += [(person, "ri_works")]  # with no grant on record nobody is asked whom it covers
    places += [
        (i, name) for i in facts["income"] for name in ("hours_per_week", "business_expenses")
    ]
    pensioners = {i["person"] for i in facts["income"] if i["type"] == "social_security"}
    if person.get("benefits") and (person.get("findings") or person["id"] in pensioners):
        places += [(person, "benefits")]  # something else says that they could be disabled
    known = [(where, name) for where, name in places if where[name] is not None]
    known = [(w, n) for w, n in known if w is not person or not _corrects(person, n)]
    where, name = draw(st.sampled_from(known))
    where[name] = [] if name == "benefits" else None
    return facts


def _hours_id(item: Raw) -> str | None:
    """The record of the hours, when they are with the job and not with the pay."""
    return (item.get("hours_record") or {}).get("fact_id")


def _answer(facts: Raw, fact: str, person: str | None, fact_id: str | None, say: bool) -> None:
    """Record an answer to one of the questions, as a worker would."""
    who = next((p for p in facts["people"] if p["id"] == person), facts["people"][0])
    items = facts["income"] + facts["expenses"] + facts["resources"]
    item = next((i for i in items if fact_id and fact_id in (i["fact_id"], _hours_id(i))), {})
    living = who["living"] or {"arrangement": "none"}
    work, school = who["work"] or {}, who["enrollment"]
    answers: dict[str, Callable[[], None]] = {
        "birth_date": lambda: who.update(birth_date="1990-05-01"),
        "homeless": lambda: who.update(
            living_arrangement="homeless" if say else "private_residence"
        ),
        "living_arrangement": lambda: who.update(living=living | {"place": "home"}),
        "arrangement": lambda: who.update(living={"arrangement": "none"}),
        "pays_reasonable_board": lambda: living.update(pays_reasonable_board=say),
        "joins_household": lambda: living.update(joins_household=say),
        "disqualifications": lambda: who.update(_matched(verification="verified")),
        "ssn": lambda: who.update(ssn="provided", ssn_record=None),
        "immigration_status": lambda: who.update(status={"status": "us_citizen"}),
        "qualified_since": lambda: who["status"].update(granted_on="2024-01-01"),
        "work_quarters": lambda: who["status"].update(qualifying_quarters=40 if say else 0),
        "disability_benefit": lambda: who.update(
            benefits=[{"benefit": "railroad_disability" if say else "none"}]
        ),
        "pregnant": lambda: who.update(pregnant=say),
        "weekly_work_hours": lambda: work.update(weekly_hours=30 if say else 0),
        "unpaid_work_hours": lambda: work.update(unpaid_hours=20 if say else 0),
        "work_program_hours": lambda: work.update(program_hours=0),
        "complying_with_tanf_work": lambda: work.update(complying_with_ri_works=say),
        "unemployment_compensation": lambda: work.update(unemployment_claim=say),
        "treatment_program": lambda: work.update(other_exemption=say),
        "countable_months_used": lambda: work.update(
            countable_months=[] if say else OUT_OF_MONTHS["countable_months"]
        ),
        "business_expenses": lambda: item.update(business_expenses=10),
        "hours_per_week": lambda: item.update(hours_per_week=25),
        "monthly_amount": lambda: item.update(frequency="monthly"),
        "medical_expense_is_for": lambda: item.update(for_person=person),
        "utility_kind": lambda: item.update(type="water_sewer"),
        "resource_use": lambda: item.update(type="home" if say else "savings"),
        "average_expenses": lambda: facts["circumstances"].update(average_expenses=say),
        "migrant_or_seasonal_farmworker": lambda: facts["circumstances"].update(farmworker=say),
        "destitute_migrant": lambda: facts["circumstances"].update(destitute=say),
        "tanf_funded_service": lambda: facts["circumstances"].update(tanf_funded_service=say),
        "energy_assistance_received": lambda: facts.update(energy_assistance={"received": say}),
        "heating_or_cooling_billed": lambda: facts.update(heating_or_cooling={"billed": say}),
        "receives_tanf": lambda: who.update(ri_works={"covered": say}),
    }
    answers |= {
        n: lambda: who.update(conditions=(who["conditions"] or {}))
        for n in (
            "earlier_statuses",
            "exempt_groups",
            "military_connection",
            "lawfully_residing_on_august_22_1996",
        )
    }
    answers |= {
        n: lambda: who.update(enrollment={"enrollment": "not_enrolled"})
        for n in (
            "enrolled_half_time",
            "in_elementary_or_high_school",
            "in_school_or_training_half_time",
        )
    }
    flags = ("unfit", "workfare", "cares_for_incapacitated", "indian", "waived_area")
    flags += ("worked_80_hours_in_30_days", "lost_regaining_work")
    answers |= {n: lambda n=n: work.update({n: say}) for n in flags}  # type: ignore[misc]
    of_school = ("work_study", "on_the_job_training", "training_program_placement")
    answers |= {
        n: lambda n=n: school.update({n: say})  # type: ignore[misc, union-attr]
        for n in (*of_school, "adequate_child_care")
    }
    if fact == "weekly_earnings":  # it comes from the income, which is asked about too
        return
    answers[fact]()
    if fact in ("pays_reasonable_board", "joins_household"):
        who["living"] = living
    if work:
        who["work"] = work


def _records(facts: Raw) -> list[Raw]:
    """Everything on record that can be verified."""
    records = [*facts["income"], *facts["expenses"], *facts["resources"]]
    records += [owner for resource in facts["resources"] for owner in resource["owners"]]
    records += [item.get("hours_record") for item in facts["income"]]
    records += [*facts["relationships"], facts["circumstances"]]
    for person in facts["people"]:
        kinds = ("status", "conditions", "enrollment", "work", "living", "ri_works")
        kinds += ("ssn_record", "disqualification_record", "pregnancy_record", *AT_HOME)
        records += [person.get(kind) for kind in kinds]
        records += [*person.get("findings", []), *person.get("benefits", [])]
    records += [facts.get("heating_or_cooling"), facts.get("energy_assistance")]
    return [record for record in records if record is not None]


def _verify_everything(facts: Raw) -> None:
    for record in _records(facts):
        record["verification"] = "verified"


def _questions(trace: Criterion) -> list[Raw]:
    """What has to be answered. Proof of identity is not: it only lets the rest come later."""
    return [f for f in _value(trace, "facts_needed") if f["fact"] != "identity"]


def _settle(
    facts: Raw, applied: date, say: Callable[[], bool], *, all_verified: bool = False
) -> Criterion:
    """Answer whatever is asked, and verify whatever has to be (or everything), until there is a
    decision."""
    for _ in range(12):
        if all_verified:
            _verify_everything(facts)
        trace = _decide(facts, applied)
        if trace.outcome in (P, F):
            return trace
        for open_fact in _questions(trace):
            _answer(facts, open_fact["fact"], open_fact["person"], open_fact["fact_id"], say())
        if trace.outcome is W:
            _verify_everything(facts)
    raise AssertionError(f"still open: {_value(trace, 'facts_needed')}")


@pytest.mark.slow(seconds=14)
@settings(max_examples=600)
@given(_people("ben"), bills)
def test_only_what_makes_a_difference_holds_up_a_decision(ben: Raw, bills: list[Raw]) -> None:
    waits = _decide(_all_but(ben, bills), DECEMBER)
    if waits.outcome is W:
        facts = _all_but(ben, bills, left_out=True)
        without = _decide(facts, DECEMBER)
        while without.outcome is U:  # nothing else helps him either
            for open_fact in _questions(without):
                _answer(facts, open_fact["fact"], open_fact["person"], open_fact["fact_id"], False)
            without = _decide(facts, DECEMBER)
        contradicted = any(r.get("verification") == "discrepant" for r in _records(facts))
        if without.outcome is W:  # whether he is a student who cannot take part is not left open
            school = facts["people"][1]["enrollment"]
            assert contradicted
            assert "discrepant" in school.values() or school.get("level") == "post_secondary"
            return
        assert without.outcome is P
        result = ("member_roles", "monthly_allotment", "members_until", "certification_end")
        with_it, without_it = ([_value(t, name) for name in result] for t in (waits, without))
        # A disqualification is in neither. The two tests after this one are about them.
        assert contradicted or with_it != without_it or TO_VERIFY[0] in _to_verify(waits)


@pytest.mark.slow(seconds=25)
@settings(max_examples=600)
@given(applications(), applied_on, st.data())
def test_a_disqualification_that_is_not_verified_counts_as_little_as_none(
    facts: Raw, applied: date, data: st.DataObject
) -> None:
    """Whatever it is and whoever it is about. It can hold up the decision but not change it."""
    found = data.draw(st.lists(st.sampled_from(KINDS), min_size=1, unique=True))
    unproved = data.draw(st.sampled_from(["unverified", "pending", "discrepant"]))
    who = data.draw(st.sampled_from(facts["people"]))
    who |= _matched(verification="verified")
    if data.draw(st.booleans()):
        _settle(facts, applied, lambda: data.draw(st.booleans()))
    nothing = _decide(facts, applied)
    who |= _matched(*found, verification=unproved)
    on_record = _decide(facts, applied)
    held_up = on_record.outcome is not nothing.outcome
    event(f"{nothing.outcome}, {'held up' if held_up else 'not held up'}")
    if held_up:
        assert (on_record.outcome, nothing.outcome in (P, F)) == (W, True)
        assert [f for f in _value(on_record, "facts_to_verify") if f["fact_id"] == RECORD]
    for name in RESULTS - HOW_IT_WAITS:
        assert _value(on_record, name) == _value(nothing, name), name


def test_a_disqualification_another_source_disputes_leaves_other_doubts_as_they_were() -> None:
    """Found by the property above (#183). Ana's electric bill is disputed and makes no difference
    either way. A disputed disqualification on record used to be tried as one more doubt, and since
    it could bar her, the bill seemed to matter too: it had to be verified as well."""
    bill = {"type": "electric", "amount": 80, "frequency": "monthly", "paid_by": "ana"}
    facts = _alone(Expenses=[bill | RECORDS[1]])
    facts["circumstances"] |= {"tanf_funded_service": False, "destitute": False} | VERIFIED
    facts["heating_or_cooling"] = {"billed": False} | VERIFIED
    nothing = _decide(facts)
    facts["people"][0] |= _matched("felony_not_in_compliance", verification="discrepant")
    on_record = _decide(facts)
    assert (nothing.outcome, on_record.outcome) == (P, W)
    assert {f["fact"] for f in _value(on_record, "facts_to_verify")} == {"disqualifications"}
    for name in RESULTS - HOW_IT_WAITS:
        assert _value(on_record, name) == _value(nothing, name), name


# These can differ while a decision waits.
HOW_IT_WAITS = {"facts_needed", "facts_to_verify", "expedited", "benefits_due_by"}
HOW_IT_WAITS |= {"monthly_allotment_without_unverified", "household_choices"}


def _benefit(trace: Criterion) -> list[Any]:
    """Who gets what, and until when."""
    why = {"household", "member_roles", "snap_household_size", "ineligible_members"}
    why |= {"gross_income", "net_income", "expedited", "benefits_due_by"}
    why |= {"facts_needed", "facts_to_verify", "facts_without_effect"}
    roles = _value(trace, "member_roles") or {}
    members = sorted(p for p, role in roles.items() if role == "member")
    return [members, *(_value(trace, name) for name in sorted(RESULTS - why))]


@pytest.mark.slow(seconds=26)
@settings(max_examples=600)
@given(applications(), applied_on, st.sampled_from(KINDS), st.data())
def test_a_decision_waits_for_a_disqualification_only_if_it_could_change_it(
    facts: Raw, applied: date, kind: str, data: st.DataObject
) -> None:
    facts["leave_out_unverified"] = False
    who = data.draw(st.sampled_from(facts["people"]))
    who |= _matched()
    nothing = _settle(facts, applied, lambda: data.draw(st.booleans()), all_verified=True)
    who |= _matched(kind, verification="verified")
    verified = _decide(facts, applied)
    who |= _matched(kind)
    waits, goes_on = _both_ways(facts, applied)
    same = verified.outcome is nothing.outcome
    same = same and (nothing.outcome is F or _benefit(verified) == _benefit(nothing))
    event(f"{nothing.outcome}, then {verified.outcome}{', the same' if same else ''}")
    assert waits.outcome is (nothing.outcome if same else W)
    # Nobody is denied while it could help, however long it takes.
    assert goes_on.outcome is (W if nothing.outcome is F and not same else nothing.outcome)
    assert _value(goes_on, "monthly_allotment") == _value(nothing, "monthly_allotment")


@pytest.mark.slow(seconds=12)
@settings(max_examples=600)
@given(_people("ben"), bills)
def test_what_another_source_contradicts_is_settled_before_the_decision(
    ben: Raw, bills: list[Raw]
) -> None:
    """7 CFR 273.2(f)(4)(iv). Unless it has no bearing on the decision at all."""
    trace = _decide(_all_but(ben, bills), DECEMBER)
    event(str(trace.outcome))
    if trace.outcome in (P, F):
        assert not any(f.contradicted for f in facts_left_out(trace))


Draw = Callable[[st.SearchStrategy[Any]], Any]
amounts = st.sampled_from([0, 60, 300, 1200, 3000])
# What else can turn out about someone: by the record it is on, the whole record or one answer.
WHOLE = {"status": statuses, "conditions": conditions, "enrollment": enrollments, "work": works}
WHOLE |= {"living": livings, "ri_works": coverages}
BESIDE: dict[str, tuple[str, st.SearchStrategy[Any]]] = {
    "birth_record": ("birth_date", st.sampled_from(BIRTHS)),
    "place_record": ("living_arrangement", st.sampled_from(sorted(LivingArrangement))),
    "pregnancy_record": ("pregnant", st.booleans()),
    "ssn_record": ("ssn", st.sampled_from(["provided", "applied", "refused"])),
    "disqualification_record": (
        "disqualifications",
        st.lists(st.sampled_from(KINDS), max_size=2, unique=True),
    ),
}


def _doubts(facts: Raw) -> dict[str, tuple[Raw, Callable[[Draw], object]]]:
    """Every record on an application, and how what it says can turn out to be something else."""
    found: dict[str, tuple[Raw, Callable[[Draw], object]]] = {}

    def add(name: str, record: Raw, **ways: st.SearchStrategy[Any]) -> None:
        found[name] = record, lambda draw: record.update({n: draw(w) for n, w in ways.items()})

    def beside(holder: Raw, kind: str) -> Raw:
        holder[kind] = holder.get(kind) or dict(VERIFIED)
        return holder[kind]  # type: ignore[no-any-return]

    home, meals = facts["living_together"][0], facts["purchase_and_prepare_together"][0]
    for who in facts["people"]:
        id = who["id"]
        for kind, ways in WHOLE.items():
            if record := who[kind]:
                found[f"{id}: {kind}"] = (
                    record,
                    lambda draw, r=record, w=ways: (new := draw(w), r.clear(), r.update(new)),
                )
        for kind, (name, ways) in BESIDE.items():
            found[f"{id}: {kind}"] = (
                beside(who, kind),
                lambda draw, p=who, n=name, w=ways: p.update({n: draw(w)}),
            )
        for n, benefit in enumerate(who.get("benefits", [])):
            add(f"{id}: benefit {n}", benefit, benefit=st.sampled_from(["none", "ssi"]))
        if id == facts["applicant"]:
            continue

        def moves_out(_: Draw, id: str = id) -> None:
            home.remove(id)
            if id in meals:
                meals.remove(id)
            facts["living_together"].append([id])

        def eats_otherwise(_: Draw, id: str = id) -> None:
            (meals.remove if id in meals else meals.append)(id)

        found[f"{id}: home"] = beside(who, "lives_with_record"), moves_out
        found[f"{id}: meals"] = beside(who, "eats_with_record"), eats_otherwise
    for related in facts["relationships"]:
        found[f"{related['a']}, {related['b']}: {related['kind']}"] = (
            related,
            lambda _, r=related: facts["relationships"].remove(r),
        )
    for n, item in enumerate(facts["income"]):
        add(f"income {n}", item, amount=amounts, type=st.sampled_from(PAID))
        found[f"hours {n}"] = (
            beside(item, "hours_record"),
            lambda draw, i=item: i.update(hours_per_week=draw(st.sampled_from([0, 10, 25, 40]))),
        )
    for n, bill in enumerate(facts["expenses"]):
        add(f"bill {n}", bill, amount=amounts)
    for n, thing in enumerate(facts["resources"]):
        add(f"resource {n}", thing, value=st.sampled_from([0, 900, 9000]))
        add(
            f"owner {n}",
            thing["owners"][0],
            share=st.sampled_from(["0.01", "0.5", "1"]),
            can_access=st.booleans(),
        )
    add("household", facts["circumstances"], **{name: st.booleans() for name in CIRCUMSTANCES})
    for name, answer in (("energy_assistance", "received"), ("heating_or_cooling", "billed")):
        if facts[name]:
            add(name, facts[name], **{answer: st.booleans()})
    return found


@pytest.mark.slow(seconds=122)
@settings(max_examples=1000)
@given(applications(), applied_on, st.data())
def test_no_decision_rests_on_what_another_source_contradicts(
    facts: Raw, applied: date, data: st.DataObject
) -> None:
    """It waits, unless the decision is the same however that turns out."""
    facts["leave_out_unverified"] = False
    facts["purchase_and_prepare_together"] = [list(facts["purchase_and_prepare_together"][0])]
    _settle(facts, applied, lambda: data.draw(st.booleans()), all_verified=True)
    doubts = _doubts(facts)
    name = data.draw(st.sampled_from(sorted(doubts)))
    record, turns_out = doubts[name]
    record["verification"] = "discrepant"
    doubtful = _decide(facts, applied)
    event(f"{name.rpartition(': ')[2].rstrip('0123456789 ')}: {doubtful.outcome}")
    if doubtful.outcome in (U, W):
        return
    turns_out(data.draw)
    record["verification"] = "verified"
    # It can raise another question, such as what kind of place someone lives in.
    settled = _settle(facts, applied, lambda: data.draw(st.booleans()), all_verified=True)
    assert settled.outcome is doubtful.outcome
    assert settled.outcome is F or _benefit(settled) == _benefit(doubtful)


# Answers nobody gave. Not where the rules take something for granted until somebody says otherwise.
UNSAID: dict[str, st.SearchStrategy[Any]] = {
    "birth_date": st.sampled_from(BIRTHS),
    "status": statuses,
    "enrollment": enrollments,
    "work": works,
    "pregnant": st.booleans(),
}


@pytest.mark.slow(seconds=37)
@settings(max_examples=1500)
@given(applications(), applied_on, st.data())
def test_no_decision_changes_however_everything_that_is_open_turns_out(
    facts: Raw, applied: date, data: st.DataObject
) -> None:
    """With any number of facts missing, not verified or contradicted at once. What is only
    unverified turns out as reported."""
    facts["leave_out_unverified"] = False
    facts["purchase_and_prepare_together"] = [list(facts["purchase_and_prepare_together"][0])]
    decided = _decide(facts, applied)
    event(str(decided.outcome))
    if decided.outcome in (U, W):
        return
    for _ in range(4):
        turned_out = copy.deepcopy(facts)
        doubts = _doubts(turned_out)
        for name in sorted(doubts):
            record, turns_out = doubts[name]
            if record.get("verification") == "discrepant":
                turns_out(data.draw)
        working = {i["person"] for i in turned_out["income"] if i["hours_per_week"]}
        for person in turned_out["people"]:
            for kind, answers in UNSAID.items():
                if person[kind] is None and decided.outcome is F:
                    person[kind] = copy.deepcopy(data.draw(answers))
            if (living := person["living"]) and living.get("joins_household") is None:
                living["joins_household"] = data.draw(st.booleans())
            if person["id"] in working and person["work"]:
                person["work"].pop("weekly_hours", None)  # the jobs say how many
        _verify_everything(turned_out)
        settled = _decide(turned_out, applied)
        if decided.outcome is F:
            assert settled.outcome is not P
        elif settled.outcome is not U:
            assert (settled.outcome, _benefit(settled)) == (P, _benefit(decided))


@pytest.mark.slow(seconds=15)
@settings(max_examples=300)
@given(applications(), applied_on, st.data())
def test_answering_every_question_always_leads_to_a_decision(
    facts: Raw, applied: date, data: st.DataObject
) -> None:
    trace = _settle(facts, applied, lambda: data.draw(st.booleans()))
    if trace.outcome is P:
        assert _value(trace, "monthly_allotment") > 0
        assert _value(trace, "certification_end") > applied
        assert "member" in _value(trace, "member_roles").values()
    else:
        assert trace.reason_codes()


@pytest.mark.slow(seconds=32)
@settings(max_examples=600)
@given(applications(), applied_on, st.data())
def test_forgetting_an_answer_never_turns_a_decision_around(
    facts: Raw, applied: date, data: st.DataObject
) -> None:
    all_verified = data.draw(st.booleans())
    before = _settle(facts, applied, lambda: data.draw(st.booleans()), all_verified=all_verified)
    after = _decide(_without(facts, data.draw), applied)
    if after.outcome is W:  # the answer had made something irrelevant that is not verified
        assert not all_verified  # nobody can verify what has not been answered
    if after.outcome in (U, W):
        return
    if after.outcome is before.outcome is F:
        return  # a household can be denied for several reasons, and one is enough
    # The answer did not matter. Nothing more is asked about someone who cannot take part, so it
    # can have been a second reason they cannot, but who cannot is the same. Without it, the
    # reason can be something that is not verified, which nobody needed to verify before.
    known, all_known = (_value(t, "ineligible_members") or {} for t in (after, before))
    left_out = set() if all_verified else {"SNAP-NOT-VERIFIED"}
    assert set(known) == set(all_known)
    assert all(set(known[p]) <= set(all_known[p]) | left_out for p in known)
    if _value(after, "member_roles") != _value(before, "member_roles"):
        assert known != all_known  # how their income counts goes by the reasons known
        return
    assert after.outcome is before.outcome
    if after.outcome is P:
        for name in ("monthly_allotment", "initial_month_allotment", "certification_end"):
            assert _value(after, name) == _value(before, name), name


@pytest.mark.slow(seconds=20)
@settings(max_examples=300)
@given(applications(), applied_on, st.integers(1, 2000), st.data())
def test_more_unearned_income_never_helps(
    facts: Raw, applied: date, more: int, data: st.DataObject
) -> None:
    _settle(facts, applied, lambda: data.draw(st.booleans()))

    def outcome(amount: int) -> tuple[Outcome, int]:
        pension = _income("ana", "pension", amount, fact_id="00000000-0000-4000-8000-000000000099")
        trace = _decide(facts | {"income": [*facts["income"], pension]}, applied)
        return trace.outcome, _value(trace, "monthly_allotment") or 0

    (before, less_income), (after, more_income) = outcome(500), outcome(500 + more)
    if before is F:
        assert after is F
    if before is P and after is P:
        assert more_income <= less_income


# -- expedited service before everything is verified (#154) --------------------------------

SHOWN = {"source": "document", "verification": "verified", "fact_id": str(uuid.UUID(int=154))}
NOT_SHOWN = {"verification": "unverified", "fact_id": str(uuid.UUID(int=154))}


def _urgent(**more: Any) -> Raw:
    """Ana has nearly nothing. That is what she says, and nothing of it is verified."""
    cash = _owned("cash", 40, verification="unverified")
    pay = _income("ana", "wages", 100, verification="unverified")
    return _case(_person("ana"), resources=[cash], income=[pay]) | {"identity": SHOWN} | more


def test_only_the_identity_has_to_be_verified_before_expedited_service() -> None:
    """7 CFR 273.2(i)(4)(i)(A), (B); RICR 1.3.9(D)(1), (3)."""
    trace = _decide(_urgent())
    assert trace.outcome is P
    # Still owed. Nothing turns on what she owns: there is no resource limit with the TANF-funded
    # service every household has (C19).
    assert _to_verify(trace) == [("income", "ana")]
    assert _value(trace, "monthly_allotment") is not None
    assert _value(trace, "benefits_due_by") == date(2026, 11, 9)
    assert _value(trace, "postponed_proof_due_by") == date(2026, 12, 2)
    for identity in (None, NOT_SHOWN, SHOWN | {"verification": "discrepant"}):
        waits = _decide(_urgent(identity=identity))
        assert waits.outcome is W
        listed = _needed(waits) if identity is None else _to_verify(waits)
        assert ("identity", "ana") in listed
        assert _value(waits, "postponed_proof_due_by") is None


@pytest.mark.parametrize(
    ("day", "months", "end"), [(15, 1, date(2026, 11, 30)), (16, 2, date(2026, 12, 31))]
)
def test_it_is_certified_only_for_what_may_be_paid_before_the_proof(
    day: int, months: int, end: date
) -> None:
    """7 CFR 273.2(i)(4)(iii)(A), (B); RICR 1.3.9(F)(4)."""
    trace = _decide(_urgent(), date(2026, 11, day))
    assert (trace.outcome, _value(trace, "certification_months")) == (P, months)
    assert _value(trace, "certification_end") == end
    assert _value(trace, "issued_with_next_month") is (months == 2)
    assert _value(trace, "interim_report_month") is None


@pytest.mark.parametrize(("day", "outcome", "months"), [(1, P, 1), (15, W, 12), (16, P, 2)])
def test_nobody_is_approved_early_for_a_month_that_pays_nothing(
    day: int, outcome: Outcome, months: int
) -> None:
    """Under $10 is not paid for the first month (7 CFR 273.10(e)(2)(ii)(B)). After the 15th the
    next month comes with it, so there is still something to pay before the proof."""
    facts = _urgent(
        income=[_income("ana", "wages", 2450, verification="unverified")],
        expenses=[_rent(2550, "ana", verification="unverified")],
        circumstances={"farmworker": False, "tanf_funded_service": True},
    )
    trace = _decide(facts, date(2026, 11, day))
    assert _value(trace, "expedited") is True
    assert (_value(trace, "initial_month_allotment") == 0) is (day > 1)
    assert (trace.outcome, _value(trace, "certification_months")) == (outcome, months)
    if outcome is W:  # so proof of the identity alone would not help either
        assert _needed(_decide(facts | {"identity": None}, date(2026, 11, day))) == []


def test_once_everything_is_verified_the_period_is_the_usual_one() -> None:
    facts = _urgent()
    for kind in ("income", "resources"):
        facts[kind][0] |= VERIFIED
    trace = _decide(facts)
    assert (trace.outcome, _value(trace, "certification_months")) == (P, 12)
    assert _value(trace, "postponed_proof_due_by") is None


def test_a_social_security_number_can_come_later() -> None:
    """7 CFR 273.2(i)(4)(i)(B); RICR 1.3.9(D)(2). Not giving one is something else."""
    facts = _urgent(people=[_person("ana", ssn=None)])
    trace = _decide(facts)
    assert (trace.outcome, _needed(trace)) == (P, [("ssn", "ana")])
    assert _decide(facts | {"identity": None}).outcome is U
    refused = _decide(_urgent(people=[_person("ana", ssn="refused")]))
    assert refused.outcome is F


def test_what_another_source_contradicts_can_be_settled_later() -> None:
    """Settling it is part of 273.2(f), which does not delay expedited service."""
    facts = _urgent()
    facts["income"][0] |= CONTRADICTED
    trace = _decide(facts)
    assert (trace.outcome, ("income", "ana") in _to_verify(trace)) == (P, True)


def test_a_question_nobody_answered_still_comes_first() -> None:
    facts = _urgent(people=[_person("ana", disqualifications=None)])
    trace = _decide(facts)
    assert (trace.outcome, _needed(trace)) == (U, [("disqualifications", "ana")])


def test_it_is_not_postponed_again_while_proof_is_owed() -> None:
    """7 CFR 273.2(i)(4)(iv); RICR 1.3.9(G)(1)."""
    trace = _decide(_urgent(owes_postponed_proof=True))
    assert (trace.outcome, _value(trace, "expedited")) == (W, True)
    assert _value(trace, "postponed_proof_due_by") is None


def test_nobody_else_gets_benefits_before_the_proof() -> None:
    facts = _urgent()
    facts["income"][0] = _income("ana", "wages", 1000, verification="unverified")
    trace = _decide(facts)
    assert (trace.outcome, _value(trace, "expedited")) == (W, False)
    assert "identity" not in {fact for fact, _ in [*_needed(trace), *_to_verify(trace)]}


@pytest.mark.slow(seconds=21)
@settings(max_examples=400)
@given(applications(), applied_on, st.data())
def test_benefits_before_the_proof_are_those_the_household_gets_with_it(
    facts: Raw, applied: date, data: st.DataObject
) -> None:
    """Whatever was reported. And nobody has them for longer than the law allows."""
    facts |= {"identity": SHOWN, "leave_out_unverified": False}
    for _ in range(12):
        trace = _decide(facts, applied)
        if trace.outcome is not U:
            break
        for f in _questions(trace):
            _answer(facts, f["fact"], f["person"], f["fact_id"], data.draw(st.booleans()))
    sooner = _value(trace, "postponed_proof_due_by") is not None
    if not sooner:
        return
    assert (trace.outcome, _value(trace, "expedited")) == (P, True)
    assert _value(trace, "certification_months") == (2 if applied.day > 15 else 1)
    assert _needed(trace) or _to_verify(trace)
    disqualified = any(p["disqualifications"] for p in facts["people"])
    _verify_everything(facts)
    for person in facts["people"]:
        person["ssn"] = person["ssn"] or "provided"
    proved = _decide(facts, applied)
    if not disqualified:  # a match bars nobody until it is verified
        assert proved.outcome in (P, U)  # a question can come up about what is now proved
        if proved.outcome is P:
            names = ("monthly_allotment", "initial_month_allotment", "member_roles")
            assert [_value(proved, n) for n in names] == [_value(trace, n) for n in names]


def test_the_explanation_does_not_call_anything_verified_that_is_not() -> None:
    trace = _decide(_urgent())
    assert not [s for s in trace.walk() if s.label == "Without what is not verified"]
    pay = [i for step in trace.walk() for i in step.inputs if i.name == "income"]
    assert pay
    assert {i.verification for i in pay} == {"unverified"}


# -- different information that makes no difference (#153) ----------------------------------


def _shown_without_effect(trace: Criterion) -> bool:
    label = "Different information, which makes no difference"
    return any(node.label == label for node in trace.walk())


def test_a_bill_another_source_contradicts_is_no_reason_to_wait_with_the_most_benefits() -> None:
    """Without income Ana gets the most there is, whatever her rent turns out to be."""
    facts = _bills(_person("ana"), expenses=[_rent(700, fact_id=RECORD) | CONTRADICTED], income=[])
    trace = _decide(facts)
    assert (trace.outcome, _to_verify(trace)) == (P, [])
    assert _value(trace, "monthly_allotment") == _value(
        _decide(facts | {"expenses": []}), "monthly_allotment"
    )
    assert _shown_without_effect(trace)


def test_a_medical_bill_of_someone_under_60_is_no_reason_to_wait() -> None:
    """Nobody is elderly or disabled, so no medical cost is deducted however much it is. Two
    contradicted records at once."""
    bills = [MEDICAL | CONTRADICTED, PREMIUM | CONTRADICTED, _rent(900, **VERIFIED)]
    facts = _bills(_person("ana"), expenses=bills, income=[_income("ana", "wages", 1000)])
    trace = _decide(facts)
    assert (trace.outcome, _to_verify(trace)) == (P, [])
    assert _shown_without_effect(trace)
    # Savings, though, could turn out over the limit, where it applies (``_beyond_reach``).
    facts["resources"] = [_owned("savings", 200) | CONTRADICTED]
    assert _decide(_beyond_reach(facts)).outcome is W


def test_a_bill_that_could_change_the_benefit_is_settled_first() -> None:
    """273.2(f)(4)(iv). Rent of 900 brings Ana more than no rent at all."""
    bills = [_rent(900, fact_id=RECORD) | CONTRADICTED]
    facts = _bills(_person("ana"), expenses=bills, income=[_income("ana", "wages", 1000)])
    trace = _decide(facts)
    assert (trace.outcome, _to_verify(trace)) == (W, [("expense", "ana")])
    assert not _shown_without_effect(trace)


def test_an_income_another_source_contradicts_is_tried_as_every_kind() -> None:
    """Under the limits as reported, but SSI or more income would change it: it waits."""
    paid = [_income("ana", "wages", 400, fact_id=RECORD) | CONTRADICTED]
    trace = _decide(_bills(_person("ana"), expenses=[], income=paid))
    assert trace.outcome is W


@pytest.mark.slow(seconds=32)
@settings(max_examples=600)
@given(applications(), applied_on, st.booleans(), st.data())
def test_what_another_source_contradicts_turns_out_as_decided(
    facts: Raw, applied: date, every_kind: bool, data: st.DataObject
) -> None:
    """Incomes, bills and resources (#153), or every kind of record (#204), several at once. Once
    the household goes on without them, however they turn out, it gets the same."""
    facts["leave_out_unverified"] = False
    facts["purchase_and_prepare_together"] = [list(facts["purchase_and_prepare_together"][0])]
    _settle(facts, applied, lambda: data.draw(st.booleans()), all_verified=True)
    doubts = _doubts(facts)
    money = sorted(n for n in doubts if n.startswith(("income", "bill", "resource", "energy")))
    kinds = money if every_kind is False else sorted(doubts)
    if not kinds:
        return
    chosen = data.draw(st.lists(st.sampled_from(kinds), min_size=1, max_size=3, unique=True))
    for name in chosen:
        doubts[name][0]["verification"] = "discrepant"
    doubtful = _decide(facts, applied)
    event(f"{len(chosen)} in doubt: {doubtful.outcome}")
    if doubtful.outcome in (U, W):
        return
    for name in chosen:
        record, turns_out = doubts[name]
        turns_out(data.draw)
        record["verification"] = "verified"
    settled = _settle(facts, applied, lambda: data.draw(st.booleans()), all_verified=True)
    assert settled.outcome is doubtful.outcome
    assert settled.outcome is F or _benefit(settled) == _benefit(doubtful)


# -- every other kind of record (#204) ------------------------------------------------------


def _ana_and_ben(**ben: Any) -> Raw:
    """Ana and Ben, who earns 300 a month: less than 80 hours at the federal minimum wage, so
    his work answers matter. Every answer is on record."""
    return _bills(
        _person("ana", work=OUT_OF_MONTHS | {"unfit": True} | VERIFIED, pregnant=False),
        _person("ben", pregnant=False, **ben),
        relationships=[_relation("spouse", "ana", "ben")],
        expenses=[_rent(700, **VERIFIED)],
        income=[_income("ben", "wages", 300)],
    )


def test_work_answers_another_source_contradicts_could_put_someone_out_over_the_time_limit() -> (
    None
):
    """Ben says he is unfit to work. If he is not, he has used his three months."""
    exempt = OUT_OF_MONTHS | {"unfit": True, "countable_months": []}
    assert _decide(_ana_and_ben(work=exempt | VERIFIED), DECEMBER).outcome is P
    out = _decide(_ana_and_ben(work=OUT_OF_MONTHS | {"weekly_hours": 0} | VERIFIED), DECEMBER)
    assert _value(out, "member_roles")["ben"] == "excluded_prorate"
    trace = _decide(_ana_and_ben(work=exempt | CONTRADICTED | {"fact_id": RECORD}), DECEMBER)
    assert trace.outcome is W


def test_a_student_exemption_another_source_contradicts_could_keep_someone_out() -> None:
    """Ben studies half time with work study. Without it, he could not take part."""
    exempt = {"level": "post_secondary", "enrollment": "half_time", "work_study": True}
    work = OUT_OF_MONTHS | {"unfit": False, "countable_months": [], "weekly_hours": 0}
    assert _decide(_ana_and_ben(enrollment=exempt | VERIFIED, work=work)).outcome is P
    doubtful = exempt | CONTRADICTED | {"fact_id": RECORD}
    assert _decide(_ana_and_ben(enrollment=doubtful, work=work)).outcome is W


def test_a_status_another_source_contradicts_is_no_reason_to_wait_if_nothing_changes() -> None:
    """Ana has no income and Ben's income is all there is: whether she can take part changes
    the benefit, so that waits. Over every limit, it doesn't."""
    status = {"status": "lawful_permanent_resident", "granted_on": "2010-01-15"}
    facts = _ana_and_ben(status=status | CONTRADICTED | {"fact_id": RECORD})
    assert _decide(facts).outcome is W
    facts["income"] = [_income("ben", "wages", 9000)]
    assert _decide(facts).outcome is F


# -- proof of each answer on a record that holds several (#155) ---------------------------------

PROVED_STATUS = {"verification": "unverified", "proved": [["status", "document"]]}
EXEMPT = {"work": {"unfit": True} | VERIFIED}  # so that only the status is open


def test_a_proved_status_is_not_put_in_doubt_by_quarters_that_wait_for_proof() -> None:
    """Ben's status is proved, and the 44 quarters of work he reports are not: only those wait,
    and without them it is the quarters that keep him out, not his status."""
    resident = RESIDENT | {"qualifying_quarters": 44} | PROVED_STATUS
    waits, decided = _both_ways(_couple(status=resident, conditions={}, **EXEMPT))
    assert (waits.outcome, _to_verify(waits)) == (W, [("work_quarters", "ben")])
    assert decided.outcome is P
    assert _value(decided, "ineligible_members") == {"ben": [NOT_VERIFIED]}
    assert [(f.fact, f.person) for f in facts_left_out(decided)] == [("work_quarters", "ben")]
    # Before #155 the record was one fact: the status waited with the quarters.
    whole = _couple(
        status=RESIDENT | {"qualifying_quarters": 44} | UNVERIFIED, conditions={}, **EXEMPT
    )
    assert _to_verify(_decide(whole, DECEMBER)) == [("immigration_status", "ben")]


def test_quarters_that_are_proved_count_beside_a_status_that_is_not() -> None:
    proved = {"verification": "unverified", "proved": [["qualifying_quarters", "fdsh_ssa"]]}
    trace = _decide(
        _couple(status=RESIDENT | {"qualifying_quarters": 44} | proved, **EXEMPT), DECEMBER
    )
    assert (trace.outcome, _to_verify(trace)) == (W, [("immigration_status", "ben")])


def test_proof_of_being_unfit_is_enough_beside_hours_that_wait_for_theirs() -> None:
    work = {"unfit": True, "program_hours": 12} | UNVERIFIED | {"proved": [["unfit", "document"]]}
    trace = _decide(_couple(**_out(**work)), DECEMBER)
    assert (trace.outcome, _to_verify(trace)) == (P, [])
    # Without the proof of being unfit, it is the record that waits.
    assert _decide(_couple(**_out(**work | {"proved": []})), DECEMBER).outcome is W


def test_an_answer_is_verified_only_if_each_answer_it_rests_on_is_proved() -> None:
    record = Recorded(proved=(("level", EvidenceSource.DOCUMENT),))
    assert record.of("level").accepted
    assert record.of("level", "enrollment") is record
    assert record.of() is record
    contradicted = Recorded(verification=VerificationStatus.DISCREPANT, proved=record.proved)
    assert contradicted.of("level").verification is VerificationStatus.VERIFIED
    assert "proved" not in Recorded().model_dump()  # snapshots made before stay the same
