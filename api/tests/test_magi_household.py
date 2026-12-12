"""MAGI household composition (42 CFR 435.603(f), #28).

The golden cases in api/golden/magi/household.yaml cover each branch with Rhode Island's
elections; these tests cover the other State options, input validation and properties that
must hold for every family.
"""

from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.golden import repository_parameters
from app.rules import EvaluationDates, Evaluator, Outcome, RuleError
from app.rules.programs.magi.household import (
    Household,
    HouseholdFacts,
    Missing,
    Options,
    Person,
    Relationship,
    derive_household,
    magi_household,
)

RI = Options(child_age_limit=19, student_age_limit=19, pregnant_in_others="one_plus_expected")
DATES = EvaluationDates(benefit_month=date(2026, 3, 1))


def _facts(applicant: str, people: list[dict[str, object]], **kw: object) -> HouseholdFacts:
    return HouseholdFacts.model_validate({"applicant": applicant, "people": people, **kw})


PREGNANT_FAMILY = {
    "people": [
        {"id": "her", "age": 28, "expected_children": 2, "expects_to_file": False},
        {"id": "spouse", "age": 30, "expects_to_file": False},
    ],
    "relationships": [{"kind": "spouse", "a": "her", "b": "spouse"}],
    "living_together": [["her", "spouse"]],
}


@pytest.mark.parametrize(("option", "size"), [("one", 2), ("two", 3), ("one_plus_expected", 4)])
def test_the_pregnancy_counting_options(option: str, size: int) -> None:
    options = Options(19, 19, option)  # type: ignore[arg-type]
    spouse = derive_household(_facts("spouse", **PREGNANT_FAMILY), options)  # type: ignore[arg-type]
    her = derive_household(_facts("her", **PREGNANT_FAMILY), options)  # type: ignore[arg-type]
    assert isinstance(spouse, Household) and spouse.family_size == size
    assert isinstance(her, Household) and her.family_size == 4  # always herself plus expected


def test_the_full_time_student_option() -> None:
    family = {
        "people": [
            {"id": "student", "age": 20, "full_time_student": True, "expects_to_file": False},
            {"id": "parent", "age": 50, "expects_to_file": False},
        ],
        "relationships": [{"kind": "parent", "a": "parent", "b": "student"}],
        "living_together": [["student", "parent"]],
    }
    option_b = Options(child_age_limit=19, student_age_limit=21, pregnant_in_others="one")
    assert derive_household(_facts("student", **family), option_b) == Household(  # type: ignore[arg-type]
        ("parent", "student"), 2, "435.603(f)(3)"
    )
    assert derive_household(_facts("parent", **family), option_b) == Household(  # type: ignore[arg-type]
        ("parent", "student"), 2, "435.603(f)(3)"
    )
    assert derive_household(_facts("student", **family), RI).members == ("student",)  # type: ignore[arg-type,union-attr]


def test_a_spouse_claimed_by_a_spouse_and_an_adult_child_claimed_by_a_parent() -> None:
    couple = {
        "people": [
            {"id": "a", "age": 60, "expects_to_file": True},
            {"id": "b", "age": 58, "expects_to_file": False, "expects_to_be_claimed_by": "a"},
        ],
        "relationships": [{"kind": "spouse", "a": "a", "b": "b"}],
        "living_together": [["a"], ["b"]],  # living apart: (f)(4) does not apply
    }
    assert derive_household(_facts("b", **couple), RI) == Household(("a", "b"), 2, "435.603(f)(2)")  # type: ignore[arg-type]
    grown = {
        "people": [
            {"id": "mom", "age": 50, "expects_to_file": True},
            {"id": "son", "age": 22, "expects_to_file": False, "expects_to_be_claimed_by": "mom"},
            {"id": "dad", "age": 52, "expects_to_file": True},
        ],
        "relationships": [
            {"kind": "parent", "a": "mom", "b": "son"},
            {"kind": "parent", "a": "dad", "b": "son"},
        ],
        "living_together": [["mom", "son", "dad"]],
    }
    # 22 is over the age limit, so (f)(2)(ii) does not apply even though the parents file apart.
    assert derive_household(_facts("son", **grown), RI) == Household(
        ("mom", "son"), 2, "435.603(f)(2)"
    )  # type: ignore[arg-type]


@pytest.mark.parametrize("recorded_on", ["mom", "dad"])
def test_parents_filing_jointly_keep_the_claiming_rule(recorded_on: str) -> None:
    other = {"mom": "dad", "dad": "mom"}[recorded_on]
    people: list[dict[str, object]] = [
        {"id": "mom", "age": 30, "expects_to_file": True},
        {"id": "dad", "age": 31, "expects_to_file": True},
        {"id": "kid", "age": 3, "expects_to_file": False, "expects_to_be_claimed_by": "mom"},
    ]
    for person in people:
        if person["id"] == recorded_on:
            person["files_jointly_with"] = other
    family = {
        "people": people,
        "relationships": [
            {"kind": "parent", "a": "mom", "b": "kid"},
            {"kind": "parent", "a": "dad", "b": "kid"},
        ],
        "living_together": [["mom", "dad", "kid"]],
    }
    # Unmarried but filing jointly, recorded on either side, is a joint return: no (f)(2)(ii).
    assert derive_household(_facts("kid", **family), RI) == Household(  # type: ignore[arg-type]
        ("kid", "mom"), 2, "435.603(f)(2)"
    )


def test_siblings_by_record_or_by_shared_parent_and_missing_ages() -> None:
    family = {
        "people": [
            {"id": "a", "age": 10, "expects_to_file": False},
            {"id": "b", "age": 12, "expects_to_file": False},
            {"id": "c", "age": 8, "expects_to_file": False},
            {"id": "p", "age": 40, "expects_to_file": False},
        ],
        "relationships": [
            {"kind": "parent", "a": "p", "b": "a"},
            {"kind": "parent", "a": "p", "b": "b"},
            {"kind": "sibling", "a": "a", "b": "c"},  # a half-sibling recorded directly
        ],
        "living_together": [["a", "b", "c", "p"]],
    }
    assert derive_household(_facts("a", **family), RI).members == ("a", "b", "c", "p")  # type: ignore[arg-type,union-attr]
    unknown = {**family, "people": [*family["people"][:3], {"id": "p", "expects_to_file": False}]}  # type: ignore[misc]
    assert derive_household(_facts("p", **unknown), RI) == Missing(("age of p",))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"applicant": "nobody"}, "not among the people: nobody"),
        ({"people": [{"id": "x"}, {"id": "x"}]}, "each person appears once"),
        ({"relationships": [{"kind": "spouse", "a": "x", "b": "x"}]}, "two different people"),
        ({"living_together": [["x"], ["x"]]}, "a person lives in one home"),
        ({"people": [{"id": "x", "expects_to_be_claimed_by": "x"}]}, "cannot claim or file"),
        ({"people": [{"id": "x", "files_jointly_with": "x"}]}, "cannot claim or file"),
        ({"relationships": [{"kind": "cousin", "a": "x", "b": "y"}]}, "kind"),
        ({"people": [{"id": "x", "age": -1}]}, "age"),
        ({"people": []}, "people"),
    ],
)
def test_inconsistent_facts_are_refused(change: dict[str, object], problem: str) -> None:
    base: dict[str, object] = {"applicant": "x", "people": [{"id": "x"}, {"id": "y"}]}
    with pytest.raises(ValidationError, match=problem):
        HouseholdFacts.model_validate({**base, **change})


def test_the_rule_records_inputs_options_and_result() -> None:
    facts = _facts("x", [{"id": "x", "age": 30, "expects_to_file": False}])
    trace = Evaluator(repository_parameters(), DATES).evaluate(magi_household, facts)
    assert trace.outcome is Outcome.PASS
    assert trace.label == "MAGI household and family size"
    assert [p.parameter_id for p in trace.parameters] == [
        "magi.household.child_age_limit",
        "magi.household.pregnant_woman_in_others_household",
    ]
    members = trace.find("household_members")
    assert members is not None and members.value == ["x"]
    assert [d.name for d in members.derived_from] == ["household_facts"]
    assert trace.find("household_basis").value == "435.603(f)(3)"  # type: ignore[union-attr]
    assert trace.find("nothing") is None
    unknown = Evaluator(repository_parameters(), DATES).evaluate(
        magi_household, _facts("x", [{"id": "x"}])
    )
    assert unknown.outcome is Outcome.UNKNOWN
    assert unknown.children[0].detail == "missing household_members, family_size"


def test_establish_needs_values() -> None:
    from app.rules import RuleContext  # the context is only made by the evaluator

    ctx = RuleContext.__new__(RuleContext)
    ctx.rule = magi_household  # type: ignore[misc]
    with pytest.raises(RuleError, match="establish needs at least one value"):
        ctx.establish("nothing")


# -- properties that hold for every family ----------------------------------------------

IDS = ["a", "b", "c", "d", "e"]


@st.composite
def families(draw: st.DrawFn) -> HouseholdFacts:
    n = draw(st.integers(min_value=1, max_value=5))
    ids = IDS[:n]
    people = []
    for i in ids:
        claimer = draw(st.sampled_from([None, *[j for j in ids if j != i]]))
        people.append(
            Person(
                id=i,
                age=draw(st.integers(min_value=0, max_value=90)),
                full_time_student=draw(st.booleans()),
                expected_children=draw(st.sampled_from([0, 0, 0, 1, 2])),
                expects_to_file=draw(st.booleans()),
                expects_to_be_claimed_by=claimer,
                claimed_by_non_custodial_parent=draw(st.booleans()),
                dependency_established=draw(st.booleans()),
            )
        )
    pairs = [(x, y) for x in ids for y in ids if x < y]
    relationships = [
        Relationship(kind=kind, a=x, b=y)
        if draw(st.booleans())
        else Relationship(kind=kind, a=y, b=x)
        for (x, y) in (
            draw(st.lists(st.sampled_from(pairs), unique=True, max_size=4)) if pairs else []
        )
        for kind in [draw(st.sampled_from(["spouse", "parent", "sibling"]))]
    ]
    homes = draw(st.lists(st.integers(min_value=0, max_value=2), min_size=n, max_size=n))
    groups = [[i for i, h in zip(ids, homes, strict=True) if h == g] for g in range(3)]
    return HouseholdFacts(
        applicant=draw(st.sampled_from(ids)),
        people=people,
        relationships=relationships,
        living_together=[g for g in groups if g],
    )


@given(facts=families(), option=st.sampled_from(["one", "two", "one_plus_expected"]))
def test_every_household_holds_the_regulations_invariants(
    facts: HouseholdFacts, option: str
) -> None:
    options = Options(19, 21, option)  # type: ignore[arg-type]
    result = derive_household(facts, options)
    assert isinstance(result, Household)  # every fact is known in these families
    members = set(result.members)
    assert facts.applicant in members
    assert list(result.members) == sorted(members)
    assert result.family_size >= len(members)
    home = {r: i for i, g in enumerate(facts.living_together) for r in g}
    for rel in facts.relationships:  # (f)(4): spouses at home are always together
        if (
            rel.kind == "spouse"
            and facts.applicant in (rel.a, rel.b)
            and home[rel.a] == home[rel.b]
        ):
            assert {rel.a, rel.b} <= members
    # The order facts are listed in never changes the answer.
    shuffled = facts.model_copy(
        update={
            "people": list(reversed(facts.people)),
            "relationships": list(reversed(facts.relationships)),
            "living_together": [list(reversed(g)) for g in reversed(facts.living_together)],
        }
    )
    assert derive_household(shuffled, options) == result
