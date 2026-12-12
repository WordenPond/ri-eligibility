"""Rhode Island MAGI coverage groups (#30). Policy cases are in api/golden/magi/coverage.yaml."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.golden import repository_parameters
from app.rules import EvaluationDates, Evaluator, Outcome
from app.rules.programs.magi.coverage import GROUPS, LABELS, CoverageFacts, magi_coverage_group

PARAMS = repository_parameters()
DATES = EvaluationDates(benefit_month=date(2026, 3, 1), application_date=date(2026, 2, 15))


def _run(household: dict[str, Any], income: list[dict[str, Any]], **kw: Any):  # type: ignore[no-untyped-def]
    facts = CoverageFacts.model_validate(
        {"income": {"household": household, "income": income}, **kw}
    )
    return Evaluator(PARAMS, DATES).evaluate(magi_coverage_group, facts)


def _value(trace: Any, name: str) -> Any:
    found = trace.find(name)
    return None if found is None else found.value


def _family(kid: dict[str, Any], *, applicant: str = "mom", spouse: bool = False) -> dict[str, Any]:
    people = [{"id": "mom", "age": 30, "expects_to_file": True}, {"id": "kid", **kid}]
    relationships = [{"kind": "parent", "a": "mom", "b": "kid"}]
    together = ["mom", "kid"]
    if spouse:
        people[0]["files_jointly_with"] = "stepdad"
        people.append(
            {"id": "stepdad", "age": 33, "expects_to_file": True, "files_jointly_with": "mom"}
        )
        relationships.append({"kind": "spouse", "a": "mom", "b": "stepdad"})
        together.append("stepdad")
    return {
        "applicant": applicant,
        "people": people,
        "relationships": relationships,
        "living_together": [together],
    }


CLAIMED = {"expects_to_file": False, "expects_to_be_claimed_by": "mom"}


def test_unknown_income_leaves_the_group_unknown() -> None:
    trace = _run(
        _family({"age": 16, **CLAIMED}),
        [{"person": "kid", "kind": "wages", "monthly_amount": 100}],
        medicare=False,
    )
    assert trace.outcome is Outcome.UNKNOWN
    (body,) = trace.children
    assert [c.label for c in body.children] == ["MAGI household income"]


def test_the_spouse_of_a_parent_living_with_them_is_in_the_parent_group() -> None:
    trace = _run(
        _family(
            {"age": 4, "expects_to_file": False, "expects_to_be_claimed_by": "mom"},
            applicant="stepdad",
            spouse=True,
        ),
        [{"person": "stepdad", "kind": "wages", "monthly_amount": 1000}],
        medicare=False,
    )
    assert _value(trace, "coverage_group") == "parent_caretaker_1931"
    assert _value(trace, "cares_for_dependent_child") is True


@pytest.mark.parametrize(
    ("kid", "cares"),
    [
        ({"age": 17}, True),
        ({"age": 18}, False),  # a dependent child is under 18 ...
        ({"age": 18, "full_time_student": True}, True),  # ... or under 19 in school full-time
        ({"age": 19, "full_time_student": True}, False),
    ],
)
def test_a_dependent_child_is_under_18_or_a_student_under_19(
    kid: dict[str, Any], cares: bool
) -> None:
    trace = _run(
        _family({**kid, "expects_to_file": True}),
        [{"person": "mom", "kind": "wages", "monthly_amount": 1000}],
        medicare=False,
    )
    assert _value(trace, "cares_for_dependent_child") is cares
    assert _value(trace, "coverage_group") == (
        "parent_caretaker_1931" if cares else "expansion_adult"
    )


def test_a_child_living_elsewhere_does_not_make_a_parent_caretaker() -> None:
    household = _family({"age": 6, "expects_to_file": False})
    household["living_together"] = [["mom"], ["kid"]]
    trace = _run(
        household, [{"person": "mom", "kind": "wages", "monthly_amount": 1000}], medicare=False
    )
    assert _value(trace, "cares_for_dependent_child") is False
    assert _value(trace, "coverage_group") == "expansion_adult"


def test_placement_waits_for_an_undecided_earlier_group() -> None:
    # The child's age is unknown, so whether mom is a parent caretaker is too. She qualifies
    # as an adult, but the parent groups come first, so her group cannot yet be told.
    trace = _run(
        _family(CLAIMED),
        [{"person": "mom", "kind": "wages", "monthly_amount": 1000}],
        medicare=False,
    )
    groups = {c.label: c.outcome for c in trace.children[0].children[1].children}
    assert groups[LABELS["parent_caretaker_1931"]] is Outcome.UNKNOWN
    assert groups[LABELS["expansion_adult"]] is Outcome.PASS
    assert trace.outcome is Outcome.UNKNOWN
    assert trace.find("coverage_group") is not None and _value(trace, "coverage_group") is None


def test_a_known_parent_outweighs_an_unknown_age_of_another_child() -> None:
    household = _family({"age": 3, **CLAIMED})
    household["people"].append({"id": "kid2", **CLAIMED})
    household["relationships"].append({"kind": "parent", "a": "mom", "b": "kid2"})
    household["living_together"] = [["mom", "kid", "kid2"]]
    trace = _run(
        household, [{"person": "mom", "kind": "wages", "monthly_amount": 1000}], medicare=False
    )
    assert _value(trace, "cares_for_dependent_child") is True


def test_unverified_income_makes_placement_provisional() -> None:
    trace = _run(
        {"applicant": "pat", "people": [{"id": "pat", "age": 40, "expects_to_file": True}]},
        [{"person": "pat", "kind": "wages", "monthly_amount": 1000, "verification": "pending"}],
        medicare=False,
    )
    assert trace.outcome is Outcome.PENDING_VERIFICATION
    assert _value(trace, "eligible_groups") == ["expansion_adult"]
    assert _value(trace, "continuous_eligibility_months") is None


@given(
    age=st.integers(min_value=0, max_value=90),
    pregnant=st.booleans(),
    medicare=st.booleans(),
    income=st.integers(min_value=0, max_value=8000),
    more=st.integers(min_value=1, max_value=3000),
)
def test_more_income_never_makes_someone_eligible(
    age: int, pregnant: bool, medicare: bool, income: int, more: int
) -> None:
    def run(amount: int) -> Outcome:
        person = {
            "id": "pat",
            "age": age,
            "expects_to_file": True,
            "expected_children": int(pregnant),
        }
        return _run(
            {"applicant": "pat", "people": [person]},
            [{"person": "pat", "kind": "wages", "monthly_amount": amount}],
            medicare=medicare,
        ).outcome

    if run(income) is Outcome.FAIL:
        assert run(income + more) is Outcome.FAIL


def test_the_groups_and_their_standards_match_the_rule_table() -> None:
    standards = PARAMS.get("magi.coverage.income_standard_fpl_ratio", date(2026, 1, 1))
    assert isinstance(standards.value, dict)
    assert set(standards.value) == set(GROUPS) == set(LABELS)
    # The RICR table's ceilings are each threshold plus the five-point disregard.
    ceilings = {g: standards.number(g) * 100 + 5 for g in GROUPS}
    assert ceilings == {
        "parent_caretaker_1931": Decimal(121),
        "other_parent_caretaker": Decimal(138),
        "pregnant": Decimal(258),
        "child": Decimal(266),
        "expansion_adult": Decimal(138),
    }


def _single(age: int | None, amount: str, *, pregnant: bool = False, medicare: bool = False):  # type: ignore[no-untyped-def]
    person = {"id": "pat", "age": age, "expects_to_file": True, "expected_children": int(pregnant)}
    return _run(
        {"applicant": "pat", "people": [person]},
        [{"person": "pat", "kind": "wages", "monthly_amount": amount}],
        medicare=medicare,
    )


@pytest.mark.parametrize(
    ("age", "groups"),
    [
        (18, ["child"]),
        (19, ["expansion_adult"]),  # children are under 19; adults 19 or older ...
        (64, ["expansion_adult"]),
        (65, []),  # ... and under 65
    ],
)
def test_age_boundaries(age: int, groups: list[str]) -> None:
    trace = _single(age, "500")
    assert _value(trace, "eligible_groups") == (groups or None)
    assert trace.outcome is (Outcome.PASS if groups else Outcome.FAIL)


def test_a_pregnant_person_is_never_in_the_adult_group() -> None:
    trace = _single(30, "500", pregnant=True)
    assert _value(trace, "eligible_groups") == ["pregnant"]


def test_income_exactly_at_the_standard_needs_no_disregard() -> None:
    # $15,960 x 1.33 / 12 = $1,768.90: at the standard; a cent more needs the disregard.
    assert _value(_single(40, "1768.90"), "disregard_applied") is False
    assert _value(_single(40, "1768.91"), "disregard_applied") is True


def test_an_undecided_group_with_a_higher_standard_takes_the_disregard() -> None:
    # Age unknown: she may be a child (261%), so the pregnancy group (253%) gets no disregard
    # and 255% FPL fails it; the result waits on her age.
    trace = _single(None, "4600", pregnant=True)
    groups = {c.label: c.outcome for c in trace.children[0].children[1].children}
    assert groups[LABELS["pregnant"]] is Outcome.FAIL
    assert groups[LABELS["child"]] is Outcome.UNKNOWN
    assert trace.outcome is Outcome.UNKNOWN
