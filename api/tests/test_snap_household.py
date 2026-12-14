"""SNAP household composition (#32). Policy cases are in api/golden/snap/household.yaml."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.golden import repository_parameters
from app.rules import EvaluationDates, Evaluator, Outcome, facts_needed
from app.rules.programs.magi.household import HouseholdFacts, magi_household
from app.rules.programs.snap.household import SnapHouseholdFacts, snap_household

PARAMS = repository_parameters()
DATES = EvaluationDates(benefit_month=date(2026, 11, 1))


def _run(**facts: Any):  # type: ignore[no-untyped-def]
    return Evaluator(PARAMS, DATES).evaluate(
        snap_household, SnapHouseholdFacts.model_validate(facts)
    )


def _needed(trace: Any) -> list[tuple[str, str | None]]:
    return [(f.fact, f.person) for f in facts_needed(trace)]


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
            [("age", "kid")],
        ),
        (
            [{"id": "mom", "age": 40}, {"id": "lodger", "arrangement": "boarder"}],
            {},
            [("pays_reasonable_board", "lodger")],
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
            [("age", "mom")],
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
            [("others_gross_monthly_income", "mom")],
        ),
    ],
)
def test_missing_facts_are_asked_for(
    people: list[dict[str, Any]], extra: dict[str, Any], needed: list[tuple[str, str]]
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
    assert _needed(trace) == needed
    assert _members(trace) is None


def test_where_the_applicant_lives_is_needed_but_the_household_is_still_worked_out() -> None:
    people = [{"id": "ana", "age": 30, "institution": None}, {"id": "dev", "age": 31}]
    facts = {
        "applicant": "ana",
        "relationships": [{"kind": "spouse", "a": "ana", "b": "dev"}],
        "living_together": [["ana", "dev"]],
    }
    trace = _run(people=people, **facts)
    assert trace.outcome is Outcome.UNKNOWN
    assert _needed(trace) == [("living_arrangement", "ana")]
    assert _members(trace) == ["ana", "dev"]
    # Not needed where a boarding house already settles it.
    boarding = [people[0] | {"arrangement": "commercial_boarding_house"}, people[1]]
    assert _run(people=boarding, **facts).reason_codes() == ["SNAP-HH-RESIDENCE"]


@pytest.mark.parametrize("related", [True, False])
def test_someone_who_lives_in_an_institution_is_in_nobodys_household(related: bool) -> None:
    """Even a spouse, and whatever the application says about living and eating together."""

    def run(place: str | None) -> Any:
        ids = ["ana", "dev", "kid"]
        return _run(
            applicant="ana",
            people=[
                {"id": "ana", "age": 30},
                {"id": "dev", "age": 31, "institution": place},
                {"id": "kid", "age": 8},
            ],
            relationships=[
                {"kind": "parent", "a": "dev", "b": "kid"},
                *([{"kind": "spouse", "a": "ana", "b": "dev"}] if related else []),
            ],
            living_together=[ids],
            purchase_and_prepare_together=[ids],
        )

    assert _members(run("none")) == ["ana", "dev", "kid"]
    away = run("institution")
    assert (away.outcome, _members(away)) == (Outcome.PASS, ["ana", "kid"])
    assert away.find("household_notes").value == [
        "dev: in no household, as a resident of an institution"
    ]
    # Their own place is asked about first: everything else can depend on it.
    asked = run(None)
    assert (asked.outcome, _needed(asked)) == (Outcome.UNKNOWN, [("living_arrangement", "dev")])
    assert _members(asked) is None


def test_where_someone_lives_is_not_asked_when_they_are_not_in_the_household() -> None:
    trace = _run(
        applicant="ana",
        people=[{"id": "ana", "age": 30}, {"id": "cal", "age": 33, "institution": None}],
        living_together=[["ana", "cal"]],
    )
    assert (trace.outcome, _members(trace)) == (Outcome.PASS, ["ana"])


def _unasked(*people: tuple[str, int], **extra: Any) -> Any:
    """Everyone shares one home and its meals, and nobody was asked who is a boarder."""
    ids = [p for p, _ in people]
    return _run(
        applicant=ids[0],
        people=[{"id": p, "age": age, "arrangement": None} for p, age in people],
        **{"living_together": [ids], "purchase_and_prepare_together": [ids], **extra},
    )


def test_boarding_is_asked_only_where_it_could_change_the_household() -> None:
    alone = _unasked(("ana", 30))
    assert (alone.outcome, _needed(alone)) == (Outcome.PASS, [])
    # A family joined by the required combinations is one household whatever the arrangement.
    family = _unasked(
        ("mom", 40),
        ("dad", 41),
        ("kid", 8),
        relationships=[
            {"kind": "spouse", "a": "mom", "b": "dad"},
            {"kind": "parent", "a": "mom", "b": "kid"},
        ],
    )
    assert (family.outcome, _members(family)) == (Outcome.PASS, ["dad", "kid", "mom"])
    # Roommates who buy and cook apart are separate already.
    apart = _unasked(("ana", 30), ("cal", 33), purchase_and_prepare_together=[["ana"], ["cal"]])
    assert (apart.outcome, _members(apart)) == (Outcome.PASS, ["ana"])
    # Sharing meals with someone unrelated: either of them could be boarding. The child goes
    # with the parent, so nobody asks about the child.
    shared = _unasked(
        ("mom", 40),
        ("kid", 8),
        ("cal", 33),
        relationships=[{"kind": "parent", "a": "mom", "b": "kid"}],
    )
    assert shared.outcome is Outcome.UNKNOWN
    assert _needed(shared) == [("arrangement", "cal"), ("arrangement", "mom")]


@pytest.mark.parametrize("age", [10, None])
def test_a_child_whose_parent_lives_elsewhere_may_be_boarding(age: int | None) -> None:
    # Nobody at home has to be with the child, so the age does not matter here.
    trace = _run(
        applicant="ana",
        people=[
            {"id": "ana", "age": 40, "arrangement": None},
            {"id": "dee", "age": 35, "arrangement": None},
            {"id": "kid", "age": age, "arrangement": None},
        ],
        relationships=[{"kind": "parent", "a": "dee", "b": "kid"}],
        living_together=[["ana", "kid"], ["dee"]],
        purchase_and_prepare_together=[["ana", "kid"], ["dee"]],
    )
    assert _needed(trace) == [("arrangement", "ana"), ("arrangement", "kid")]


def test_who_must_be_together_is_settled_before_anyone_is_asked_about_boarding() -> None:
    ids = ["cal", "kid", "mom"]
    trace = _run(
        applicant="mom",
        people=[
            {"id": "mom", "age": 40, "arrangement": None},
            {"id": "kid", "age": None, "arrangement": None},
            {"id": "cal", "age": 33, "arrangement": None},
        ],
        relationships=[{"kind": "parent", "a": "mom", "b": "kid"}],
        living_together=[ids],
        purchase_and_prepare_together=[ids],
    )
    assert _needed(trace) == [("age", "kid")]


def test_a_child_under_parental_control_may_be_a_foster_child() -> None:
    control = {"relationships": [{"kind": "parental_control", "a": "nana", "b": "tia"}]}
    assert _needed(_unasked(("nana", 66), ("tia", 15), **control)) == [("arrangement", "tia")]
    adult = _unasked(("nana", 66), ("tia", 19), purchase_and_prepare_together=[], **control)
    assert (adult.outcome, _members(adult)) == (Outcome.PASS, ["nana"])
    elsewhere = _unasked(("nana", 66), ("tia", 15), living_together=[["nana"], ["tia"]], **control)
    assert (elsewhere.outcome, _members(elsewhere)) == (Outcome.PASS, ["nana"])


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


KID = {"id": "kid", "age": 10, "arrangement": "foster"}


@pytest.mark.parametrize("paid", [None, True, False])
def test_only_the_request_of_the_household_counts_for_a_foster_child(paid: bool | None) -> None:
    """Whoever is in foster care is a boarder (7 CFR 273.1(b)(4)), so nobody asks who pays."""

    def members(asks: bool | None) -> tuple[Any, Any]:
        kid = KID | {"pays_reasonable_board": paid, "included_at_household_request": asks}
        trace = _run(
            applicant="host",
            people=[{"id": "host", "age": 50}, kid],
            living_together=[["host", "kid"]],
            purchase_and_prepare_together=[["host", "kid"]],
        )
        return _members(trace), _needed(trace)

    assert [members(asks) for asks in (None, False)] == [(["host"], [])] * 2
    assert members(True) == (["host", "kid"], [])


BOARDS = {"arrangement": "boarder", "pays_reasonable_board": True}
ASKED = {"included_at_household_request": True}


@pytest.mark.parametrize("arrangement", [KID, BOARDS])
@pytest.mark.parametrize(
    ("applicant", "meals", "household"),
    [
        ("host", [["host"]], ["host", "kid", "wife"]),  # whoever was said to share the meals
        ("host", [], ["host", "kid", "wife"]),
        ("host", [["tom", "kid"]], ["host", "wife"]),  # included by the one who feeds them
        ("tom", [["tom", "kid"]], ["kid", "tom"]),
        ("host", [["tom", "kid", "host"]], ["host", "kid", "tom", "wife"]),
        ("kid", [["host", "kid"]], ["host", "kid", "wife"]),
        ("kid", [["wife", "kid"]], ["host", "kid", "wife"]),
    ],
)
def test_a_request_to_include_someone_comes_from_whoever_provides_the_meals(
    arrangement: dict[str, Any], applicant: str, meals: list[list[str]], household: list[str]
) -> None:
    trace = _run(
        applicant=applicant,
        people=[
            *({"id": id, "age": 40} for id in ("host", "wife", "tom")),
            arrangement | ASKED | {"id": "kid", "age": 30},
        ],
        relationships=[{"kind": "spouse", "a": "host", "b": "wife"}],
        living_together=[["host", "wife", "tom", "kid"]],
        purchase_and_prepare_together=meals,
    )
    assert (trace.outcome, _members(trace)) == (Outcome.PASS, household)


@pytest.mark.parametrize(
    ("others", "meals"),
    [
        ([], []),
        ([BOARDS | ASKED | {"id": "tom", "age": 40}], [["kid", "tom"]]),  # boards there as well
        ([{"id": "host", "age": 40}], []),  # nobody said that they eat together
    ],
)
def test_nobody_boards_with_themselves(others: list[dict[str, Any]], meals: Any) -> None:
    """A boarder cannot take part without the household that provides the board ((b)(3)(ii))."""
    trace = _run(
        applicant="kid",
        people=[KID | ASKED, *others],
        living_together=[["kid", *(p["id"] for p in others)]],
        purchase_and_prepare_together=meals,
    )
    assert trace.reason_codes() == ["SNAP-HH-BOARDER"]


def test_a_roomer_can_include_a_foster_child_of_their_own() -> None:
    people = [{"id": "host", "age": 50}, {"id": "rod", "age": 30, "arrangement": "roomer"}]
    trace = _run(
        applicant="rod",
        people=[*people, KID | ASKED],
        living_together=[["host", "rod", "kid"]],
        purchase_and_prepare_together=[["rod", "kid"]],
    )
    assert _members(trace) == ["kid", "rod"]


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


@pytest.mark.parametrize("terms", ["boarder", "roomer", "live_in_attendant", "foster"])
def test_nobody_boards_with_a_relative_they_must_be_together_with(terms: str) -> None:
    def members(applicant: str, age: int, **mom: Any) -> Any:
        trace = _run(
            applicant=applicant,
            people=[
                {"id": "mom", "age": 45, **mom},
                {"id": "gil", "age": 47},  # the mother's partner
                {"id": "son", "age": age, "arrangement": terms, "pays_reasonable_board": True},
            ],
            relationships=[{"kind": "parent", "a": "mom", "b": "son"}],
            living_together=[["gil", "mom", "son"]],
            purchase_and_prepare_together=[["gil", "mom", "son"]],
        )
        return trace.outcome, _members(trace)

    everyone = (Outcome.PASS, ["gil", "mom", "son"])
    assert [members(who, 20) for who in ("mom", "gil", "son")] == [everyone] * 3
    # From 22 on a child need not be with a parent, so they can live there on such terms.
    assert members("mom", 22) == (Outcome.PASS, ["gil", "mom"])
    # A mother who boards there herself brings her child along: the two board with gil.
    boarding = {"arrangement": "boarder", "pays_reasonable_board": True}
    assert members("gil", 20, **boarding) == (Outcome.PASS, ["gil"])


def test_a_boarders_family_goes_along_however_far_it_reaches() -> None:
    ids = ["host", "lodger", "wife", "teen", "baby"]
    trace = _run(
        applicant="host",
        people=[
            {"id": "host", "age": 50},
            {"id": "lodger", "age": 40, "arrangement": "boarder", "pays_reasonable_board": True},
            {"id": "wife", "age": 39},
            {"id": "teen", "age": 17},
            {"id": "baby", "age": 0},
        ],
        relationships=[
            {"kind": "spouse", "a": "wife", "b": "lodger"},
            {"kind": "parent", "a": "wife", "b": "teen"},
            {"kind": "parent", "a": "teen", "b": "baby"},
        ],
        living_together=[ids],
        purchase_and_prepare_together=[ids],
    )
    assert (trace.outcome, _members(trace)) == (Outcome.PASS, ["host"])
    assert trace.find("household_notes").value == []  # type: ignore[union-attr]


def test_who_boards_with_whom_is_settled_by_the_whole_family() -> None:
    # gran looks after kid, whose other parent boards there. All three must be together, and
    # gran lives there on no terms of her own.
    ids = ["gran", "kid", "ria"]
    trace = _run(
        applicant="gran",
        people=[
            {"id": "gran", "age": 60},
            {"id": "kid", "age": 8},
            {"id": "ria", "age": 30, "arrangement": "boarder", "pays_reasonable_board": None},
        ],
        relationships=[
            {"kind": "parent", "a": "ria", "b": "kid"},
            {"kind": "parental_control", "a": "gran", "b": "kid"},
        ],
        living_together=[ids],
        purchase_and_prepare_together=[ids],
    )
    assert (trace.outcome, _members(trace)) == (Outcome.PASS, ids)  # and nobody asks about board
    assert trace.find("household_notes").value == [  # type: ignore[union-attr]
        "ria: lives with relatives, so not a boarder, roomer or attendant"
    ]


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
