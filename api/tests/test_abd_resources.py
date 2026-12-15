"""The resource test under the SSI method (#38). Policy cases are in api/golden/abd/resources.yaml;
these test what holds for any amounts, and what has to be asked."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.golden import repository_parameters
from app.rules import Criterion, EvaluationDates, Evaluator, Outcome
from app.rules.programs.abd.resources import SsiResourceFacts, SsiResourceKind, countable_resources
from app.rules.programs.magi.income import IncomeKind

PARAMS = repository_parameters()
DATES = EvaluationDates(benefit_month=date(2026, 6, 1), application_date=date(2026, 6, 2))
values = st.integers(min_value=0, max_value=60000)
# Resources whose counted amount never falls as their value rises.
KINDS: list[dict[str, Any]] = [
    {"kind": "savings"},
    {"kind": "vehicle", "used_for_transportation": True},
    {"kind": "vehicle", "used_for_transportation": False},
    {"kind": "burial_fund"},
    {"kind": "irrevocable_burial_contract"},
    {"kind": "life_insurance", "face_value": 10000},
    {"kind": "home", "principal_residence": False},
    {"kind": "retirement_account", "retirement_access": "lump_sum_available"},
]


def _run(resources: list[dict[str, Any]], people: tuple[str, ...] = ("ann",)) -> Criterion:
    facts = SsiResourceFacts.model_validate(
        {
            "people": list(people),
            "standard": "ead",
            "resources": [{"owners": [people[0]], **r} for r in resources],
        }
    )
    return Evaluator(PARAMS, DATES).evaluate(countable_resources, facts)


def _count(resources: list[dict[str, Any]], people: tuple[str, ...] = ("ann",)) -> Decimal:
    found = _run(resources, people).find("countable_resources")
    assert found is not None
    return Decimal(found.value)


@given(
    a=st.sampled_from(KINDS),
    b=st.sampled_from(KINDS),
    first=values,
    second=values,
    more=st.integers(min_value=1, max_value=5000),
)
def test_owning_more_never_counts_as_less(
    a: dict[str, Any], b: dict[str, Any], first: int, second: int, more: int
) -> None:
    before = _count([{**a, "value": first}, {**b, "value": second}])
    after = _count([{**a, "value": first + more}, {**b, "value": second}])
    assert before <= after
    added = _count([{**a, "value": first}, {**b, "value": second}, {"kind": "cash", "value": more}])
    assert added == before + more
    assert 0 <= before <= first + second


@given(a=st.sampled_from(KINDS), value=values)
def test_whoever_passes_alone_passes_as_a_couple(a: dict[str, Any], value: int) -> None:
    alone = _run([{**a, "value": value}])
    couple = _run([{**a, "value": value}], people=("ann", "bob"))
    if alone.outcome is Outcome.PASS:
        assert couple.outcome is Outcome.PASS


@pytest.mark.parametrize(
    ("resource", "needed"),
    [
        ({"kind": "retirement_account"}, "what ann can draw from the retirement fund"),
        ({"kind": "other_real_property"}, "what ann's other real property is used for"),
        (
            {"kind": "other_real_property", "use": "income_producing"},
            "the net annual income of ann's property",
        ),
        ({"kind": "vehicle"}, "whether ann's vehicle is used for transportation"),
        ({"kind": "life_insurance"}, "the face value of ann's life insurance"),
        ({"kind": "trust"}, "how to count ann's trust (#201)"),
        (
            {"kind": "savings", "time_limited": "relocation"},
            "when ann received the relocation funds",
        ),
    ],
)
def test_what_has_to_be_asked(resource: dict[str, Any], needed: str) -> None:
    trace = _run([{**resource, "value": 100}])
    assert trace.outcome is Outcome.UNKNOWN
    found = trace.find("facts_needed")
    assert found is not None and found.value == [needed]


def test_more_than_one_home_and_other_property() -> None:
    assert _count(
        [
            {"kind": "home", "value": 300000, "principal_residence": True},
            {"kind": "home", "value": 1000, "principal_residence": True},
            {"kind": "other_real_property", "value": 900, "use": "other"},
            {
                "kind": "retirement_account",
                "value": 9000,
                "retirement_access": "no_payout_available",
            },
        ]
    ) == Decimal(1900)
    # Life insurance on someone not applying is left out too, but doesn't reduce the burial
    # exclusion.
    assert _count(
        [
            {"kind": "life_insurance", "value": 800, "face_value": 3000, "insured": "kid"},
            {"kind": "burial_fund", "value": 1500},
        ]
    ) == Decimal(0)
    # A joint share is rounded down to the cent.
    assert _count([{"kind": "savings", "value": "100.01", "other_owners": 1}]) == Decimal("50.00")


def test_every_kind_has_a_treatment_the_rules_know() -> None:
    for on in (date(2026, 3, 19), date(2027, 1, 1)):
        resources = PARAMS.get("abd.resources.treatment", on).value
        assert set(resources) == set(SsiResourceKind)
        assert set(resources.values()) <= {
            "counted",
            "excluded",
            "not_yet",
            "retirement",
            "home",
            "real_property",
            "vehicle",
            "life_insurance",
            "burial_fund",
            "irrevocable_burial",
        }
    income = PARAMS.get("abd.income.treatment", date(2026, 3, 1)).value
    assert set(income) == set(IncomeKind)
    assert set(income.values()) <= {
        "earned",
        "unearned",
        "based_on_need",
        "depends_on_need",
        "excluded",
        "in_kind",
        "month_received",
    }


def test_refused_inputs() -> None:
    with pytest.raises(ValidationError, match="not applying: cy"):
        SsiResourceFacts.model_validate(
            {
                "people": ["ann"],
                "standard": "ead",
                "resources": [{"owners": ["cy"], "kind": "cash", "value": 1}],
            }
        )
    with pytest.raises(ValidationError, match="two different people"):
        SsiResourceFacts.model_validate({"people": ["ann", "ann"], "standard": "ead"})
    with pytest.raises(ValidationError, match="listed twice"):
        SsiResourceFacts.model_validate(
            {
                "people": ["ann"],
                "standard": "ead",
                "resources": [{"owners": ["ann", "ann"], "kind": "cash", "value": 1}],
            }
        )
    with pytest.raises(ValidationError, match="share"):
        _run([{"kind": "cash", "value": 1, "share": 2}])
    with pytest.raises(ValidationError, match="standard"):
        SsiResourceFacts.model_validate({"people": ["ann"], "standard": "ltss"})
    assert _count([]) == 0
