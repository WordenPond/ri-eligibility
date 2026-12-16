"""Medicaid for elders and adults with disabilities (#231). Policy cases are in
api/golden/abd/ead.yaml and ead_month.yaml; these test what holds for every input, and the inputs
refused."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.golden import repository_parameters
from app.rules import Criterion, EvaluationDates, Evaluator, Outcome
from app.rules.programs.abd.ead import EadFacts, ead, ead_month
from app.rules.programs.abd.ead_application import EadApplicationFacts

PARAMS = repository_parameters()
DECEMBER = EvaluationDates(benefit_month=date(2026, 12, 1), application_date=date(2026, 12, 3))
RANK = {Outcome.FAIL: 0, Outcome.UNKNOWN: 1, Outcome.PENDING_VERIFICATION: 2, Outcome.PASS: 2}
money = st.decimals(min_value=0, max_value=20000, places=2)


def _facts(income: Decimal, savings: Decimal = Decimal(0), **more: Any) -> EadFacts:
    return EadFacts.model_validate(
        {
            "applicant": "ann",
            "age": 70,
            "receives_ssi": False,
            "income": {
                "people": ["ann"],
                "income": [{"person": "ann", "kind": "social_security", "monthly_amount": income}],
            },
            "resources": [{"owners": ["ann"], "kind": "savings", "value": savings}],
        }
        | more
    )


def _run(facts: EadFacts, dates: EvaluationDates = DECEMBER) -> Criterion:
    rule = ead if dates.application_date == DECEMBER.application_date else ead_month
    return Evaluator(PARAMS, dates).evaluate(rule, facts)


@given(a=money, b=money)
def test_more_income_never_helps(a: Decimal, b: Decimal) -> None:
    low, high = sorted((a, b))
    assert RANK[_run(_facts(high)).outcome] <= RANK[_run(_facts(low)).outcome]


@given(a=money, b=money)
def test_more_savings_never_help(a: Decimal, b: Decimal) -> None:
    low, high = sorted((a, b))
    more, less = _facts(Decimal(500), high), _facts(Decimal(500), low)
    assert RANK[_run(more).outcome] <= RANK[_run(less).outcome]


@given(back=st.integers(min_value=0, max_value=12))
def test_a_month_is_never_covered_beyond_the_reach(back: int) -> None:
    applied = date(2026, 11, 10)
    month = date(2026 + (10 - back) // 12, (10 - back) % 12 + 1, 1)
    dates = EvaluationDates(benefit_month=month, application_date=applied)
    decided = Evaluator(PARAMS, dates).evaluate(ead_month, _facts(Decimal(500)))
    assert (decided.outcome is Outcome.PASS) == (back <= 3)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"applicant": "bo"}, "the applicant must be among"),
        ({"income": {"people": ["ann"], "ineligible_parents": ["cy"]}}, "not from parents"),
    ],
)
def test_what_the_rule_refuses(change: dict[str, Any], message: str) -> None:
    facts = {"applicant": "ann", "income": {"people": ["ann"]}} | change
    with pytest.raises(ValidationError, match=message):
        EadFacts.model_validate(facts)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"applying": ["bo"]}, "the applicant must be applying"),
        ({"spouse_at_home": "bo"}, "people are exactly"),
        (
            {"income": [{"person": "cy", "type": "wages", "amount": 1, "frequency": "monthly"}]},
            "neither applying nor the spouse",
        ),
    ],
)
def test_what_the_application_rule_refuses(change: dict[str, Any], message: str) -> None:
    facts = {"applicant": "ann", "applying": ["ann"], "people": [{"person": "ann"}]} | change
    with pytest.raises(ValidationError, match=message):
        EadApplicationFacts.model_validate(facts)
