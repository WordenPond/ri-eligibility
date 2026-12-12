"""SNAP household composition (#32). Policy cases are in api/golden/snap/household.yaml."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.golden import repository_parameters
from app.rules import EvaluationDates, Evaluator, Outcome
from app.rules.programs.magi.household import HouseholdFacts, magi_household
from app.rules.programs.snap.household import SnapHouseholdFacts, snap_household

PARAMS = repository_parameters()
DATES = EvaluationDates(benefit_month=date(2026, 11, 1))


def _run(**facts: Any):  # type: ignore[no-untyped-def]
    return Evaluator(PARAMS, DATES).evaluate(
        snap_household, SnapHouseholdFacts.model_validate(facts)
    )


def _members(trace: Any) -> Any:
    found = trace.find("snap_household_members")
    return None if found is None else found.value


def test_refused_inputs() -> None:
    with pytest.raises(ValidationError, match="each person appears once"):
        SnapHouseholdFacts.model_validate({"applicant": "a", "people": [{"id": "a"}, {"id": "a"}]})
    with pytest.raises(ValidationError, match="not among the people: zed"):
        SnapHouseholdFacts.model_validate(
            {"applicant": "a", "people": [{"id": "a"}], "living_together": [["a", "zed"]]}
        )
    with pytest.raises(ValidationError, match="lives in one home"):
        SnapHouseholdFacts.model_validate(
            {
                "applicant": "a",
                "people": [{"id": "a"}, {"id": "b"}],
                "living_together": [["a", "b"], ["a"]],
            }
        )
    with pytest.raises(ValidationError, match="two different people"):
        SnapHouseholdFacts.model_validate(
            {
                "applicant": "a",
                "people": [{"id": "a"}],
                "relationships": [{"kind": "spouse", "a": "a", "b": "a"}],
            }
        )


@pytest.mark.parametrize(
    ("people", "extra", "needed"),
    [
        (
            [{"id": "mom", "age": 40}, {"id": "kid"}],
            {"relationships": [{"kind": "parent", "a": "mom", "b": "kid"}]},
            ["age of kid"],
        ),
        (
            [{"id": "mom", "age": 40}, {"id": "lodger", "arrangement": "boarder"}],
            {},
            ["whether lodger pays a reasonable amount for board"],
        ),
        (
            [
                {
                    "id": "mom",
                    "unable_to_prepare_meals": True,
                    "separate_household_requested": True,
                },
                {"id": "son", "age": 30},
            ],
            {},
            ["age of mom"],
        ),
        (
            [
                {
                    "id": "mom",
                    "age": 70,
                    "unable_to_prepare_meals": True,
                    "separate_household_requested": True,
                },
                {"id": "son", "age": 30},
            ],
            {},
            ["gross monthly income of the others in the home"],
        ),
    ],
)
def test_missing_facts_are_asked_for(
    people: list[dict[str, Any]], extra: dict[str, Any], needed: list[str]
) -> None:
    ids = [p["id"] for p in people]
    trace = _run(
        applicant="mom",
        people=people,
        living_together=[ids],
        purchase_and_prepare_together=[ids],
        **extra,
    )
    assert trace.outcome is Outcome.UNKNOWN
    assert trace.find("facts_needed").value == needed  # type: ignore[union-attr]


def test_a_parent_and_child_in_different_homes_are_not_combined() -> None:
    trace = _run(
        applicant="mom",
        people=[{"id": "mom", "age": 40}, {"id": "kid"}],
        relationships=[{"kind": "parent", "a": "mom", "b": "kid"}],
        living_together=[["mom"], ["kid"]],
    )
    assert _members(trace) == ["mom"]


def test_a_foster_child_is_not_combined_by_parental_control() -> None:
    trace = _run(
        applicant="host",
        people=[
            {"id": "host", "age": 50},
            {"id": "kid", "age": 10, "arrangement": "foster", "pays_reasonable_board": True},
        ],
        relationships=[{"kind": "parental_control", "a": "host", "b": "kid"}],
        living_together=[["host", "kid"]],
    )
    assert _members(trace) == ["host"]


def test_the_elderly_option_needs_age_60_and_takes_the_spouse_along() -> None:
    def run(age: int, others_income: int) -> Any:
        return _members(
            _run(
                applicant="gramps",
                people=[
                    {
                        "id": "gramps",
                        "age": age,
                        "unable_to_prepare_meals": True,
                        "separate_household_requested": True,
                    },
                    {"id": "gran", "age": 70},
                    *({"id": f"kid{n}", "age": 40} for n in range(9)),
                ],
                relationships=[{"kind": "spouse", "a": "gramps", "b": "gran"}],
                living_together=[["gramps", "gran", *(f"kid{n}" for n in range(9))]],
                purchase_and_prepare_together=[["gramps", "gran", *(f"kid{n}" for n in range(9))]],
                others_gross_monthly_income=others_income,
            )
        )

    # Nine others: 165% limit is $7,662 + $781 = $8,443 in FY2027.
    assert run(70, 8443) == ["gramps", "gran"]
    assert len(run(70, 8444)) == 11
    assert len(run(59, 0)) == 11  # under 60


def test_alone_at_home_the_elderly_option_changes_nothing() -> None:
    trace = _run(
        applicant="gramps",
        people=[
            {
                "id": "gramps",
                "age": 70,
                "unable_to_prepare_meals": True,
                "separate_household_requested": True,
            }
        ],
        others_gross_monthly_income=0,
    )
    assert _members(trace) == ["gramps"]


def test_a_boarders_spouse_goes_with_the_boarder_and_cheap_board_makes_a_member() -> None:
    people = [
        {"id": "host", "age": 50},
        {"id": "lodger", "age": 40, "arrangement": "boarder", "pays_reasonable_board": True},
        {"id": "wife", "age": 39},
    ]
    common = {
        "relationships": [{"kind": "spouse", "a": "lodger", "b": "wife"}],
        "living_together": [["host", "lodger", "wife"]],
        "purchase_and_prepare_together": [["host", "wife", "lodger"]],
    }
    assert _members(_run(applicant="host", people=people, **common)) == ["host"]
    assert _run(applicant="wife", people=people, **common).outcome is Outcome.FAIL
    cheap = [*people[:1], {**people[1], "pays_reasonable_board": False}, people[2]]
    assert _members(_run(applicant="host", people=cheap, **common)) == ["host", "lodger", "wife"]


def test_someone_eating_apart_does_not_break_the_others_meal_group() -> None:
    trace = _run(
        applicant="a",
        people=[
            {"id": "a", "age": 30},
            {"id": "r", "age": 30, "arrangement": "roomer"},
            {"id": "b", "age": 30},
        ],
        living_together=[["a", "r", "b"]],
        purchase_and_prepare_together=[["a", "r", "b"]],
    )
    assert _members(trace) == ["a", "b"]


def test_the_sizes_and_notes() -> None:
    trace = _run(
        applicant="gramps",
        people=[
            {
                "id": "gramps",
                "age": 78,
                "unable_to_prepare_meals": True,
                "separate_household_requested": True,
            },
            {"id": "daughter", "age": 50},
        ],
        living_together=[["gramps", "daughter"]],
        purchase_and_prepare_together=[["gramps", "daughter"]],
        others_gross_monthly_income=Decimal(5000),
    )
    assert trace.find("household_notes").value == [  # type: ignore[union-attr]
        "gramps: separate household not granted, others' income over 165% of poverty"
    ]
    assert trace.find("snap_household_size").value == 2  # type: ignore[union-attr]


def test_adult_siblings_are_one_snap_household_but_two_magi_households() -> None:
    snap = _run(
        applicant="ana",
        people=[{"id": "ana", "age": 30}, {"id": "ben", "age": 27}],
        living_together=[["ana", "ben"]],
        purchase_and_prepare_together=[["ana", "ben"]],
    )
    assert _members(snap) == ["ana", "ben"]
    for who in ("ana", "ben"):
        facts = HouseholdFacts.model_validate(
            {
                "applicant": who,
                "people": [
                    {"id": "ana", "age": 30, "expects_to_file": True},
                    {"id": "ben", "age": 27, "expects_to_file": True},
                ],
                "relationships": [{"kind": "sibling", "a": "ana", "b": "ben"}],
                "living_together": [["ana", "ben"]],
            }
        )
        magi = Evaluator(PARAMS, DATES).evaluate(magi_household, facts)
        assert magi.find("household_members").value == [who]  # type: ignore[union-attr]


def test_spouses_living_apart_are_not_combined() -> None:
    trace = _run(
        applicant="ana",
        people=[{"id": "ana", "age": 30}, {"id": "dev", "age": 31}],
        relationships=[{"kind": "spouse", "a": "ana", "b": "dev"}],
        living_together=[["ana"], ["dev"]],
    )
    assert _members(trace) == ["ana"]


def test_parental_control_combines_only_children_under_18() -> None:
    def members(age: int) -> Any:
        return _members(
            _run(
                applicant="nana",
                people=[{"id": "nana", "age": 66}, {"id": "tia", "age": age}],
                relationships=[{"kind": "parental_control", "a": "nana", "b": "tia"}],
                living_together=[["nana", "tia"]],
            )
        )

    assert members(17) == ["nana", "tia"]
    assert members(18) == ["nana"]  # unlike a parent's child, who is combined until 22


@pytest.mark.parametrize(
    ("unable", "requested", "age", "separate"),
    [
        (True, True, 60, True),  # 60 or older
        (False, True, 70, False),  # able to prepare meals
        (True, False, 70, False),  # did not ask
    ],
)
def test_the_elderly_option_needs_inability_a_request_and_age_60(
    unable: bool, requested: bool, age: int, separate: bool
) -> None:
    trace = _run(
        applicant="gramps",
        people=[
            {
                "id": "gramps",
                "age": age,
                "unable_to_prepare_meals": unable,
                "separate_household_requested": requested,
            },
            {"id": "daughter", "age": 40},
        ],
        living_together=[["gramps", "daughter"]],
        purchase_and_prepare_together=[["gramps", "daughter"]],
        others_gross_monthly_income=100,
    )
    assert _members(trace) == (["gramps"] if separate else ["daughter", "gramps"])


def test_a_commercial_boarding_house_resident_cannot_take_part() -> None:
    trace = _run(
        applicant="pat",
        people=[{"id": "pat", "age": 40, "arrangement": "commercial_boarding_house"}],
    )
    assert trace.outcome is Outcome.FAIL
    assert trace.reason_codes() == ["SNAP-HH-RESIDENCE"]
