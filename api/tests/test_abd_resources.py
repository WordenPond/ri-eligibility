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
from app.rules.programs.abd.resources import (
    SsiResourceFacts,
    SsiResourceKind,
    countable_resources,
    without_deeming,
)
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


def _run(
    resources: list[dict[str, Any]], people: tuple[str, ...] = ("ann",), standard: str = "ead"
) -> Criterion:
    facts = SsiResourceFacts.model_validate(
        {
            "people": list(people),
            "standard": standard,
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
        ({"kind": "trust"}, "whether ann's trust was funded with their own assets"),
        (
            {"kind": "savings", "time_limited": "relocation"},
            "when ann received the relocation funds",
        ),
        ({"kind": "trust", "trust_own_assets": True}, "whether ann's trust can be revoked"),
        (
            {"kind": "trust", "trust_own_assets": False},
            "what the terms of ann's trust let them have",
        ),
        (
            {"kind": "savings", "federal_exclusion": "appeal_payment"},
            "when ann received the appeal_payment funds",
        ),
        (
            {"kind": "savings", "time_limited": "home_repair_set_aside", "standard": "ltss"},
            "when ann set the home repair funds aside",
        ),
    ],
)
def test_what_has_to_be_asked(resource: dict[str, Any], needed: str) -> None:
    standard = resource.pop("standard", "ead")
    trace = _run([{**resource, "value": 100}], standard=standard)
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
            "annuity",
            "trust",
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
        SsiResourceFacts.model_validate({"people": ["ann"], "standard": "nursing_home"})
    assert _count([]) == 0


def test_refused_deeming_and_ltss() -> None:
    def refused(match: str, **facts: Any) -> None:
        with pytest.raises(ValidationError, match=match):
            SsiResourceFacts.model_validate({"people": ["ann"], "standard": "ead", **facts})

    refused("to one applicant", people=["ann", "cy"], ineligible_spouse="bob")
    refused("not both", ineligible_spouse="bob", ineligible_parents=["dee"])
    refused("for one applicant", standard="ltss", ineligible_spouse="bob")
    refused("community spouse is for LTSS", community_spouse="bob")
    refused("not also a spouse", ineligible_spouse="ann")


def test_without_deeming_keeps_the_applicant_s_share() -> None:
    facts = SsiResourceFacts.model_validate(
        {
            "people": ["ann"],
            "ineligible_spouse": "bob",
            "standard": "msp",
            "resources": [
                {"owners": ["ann", "bob"], "kind": "savings", "value": 1000},
                {"owners": ["bob"], "kind": "savings", "value": 5000},
            ],
        }
    )
    own = without_deeming(facts)
    assert own.ineligible_spouse is None
    assert [(r.owners, r.other_owners) for r in own.resources] == [(["ann"], 1)]
    found = Evaluator(PARAMS, DATES).evaluate(countable_resources, own).find("countable_resources")
    assert found is not None and Decimal(found.value) == 500
