"""Community medically needy (#39). Policy cases are in api/golden/abd/medically_needy.yaml; these
test what holds for every input, and the inputs refused."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.golden import repository_parameters
from app.rules import Criterion, EvaluationDates, Evaluator, Outcome
from app.rules.programs.abd.medically_needy import MedicallyNeedyFacts, medically_needy

PARAMS = repository_parameters()
DATES = EvaluationDates(application_date=date(2026, 6, 10), benefit_month=date(2026, 6, 1))
RESOURCES = {"people": ["ann"], "standard": "medically_needy"}


def _income(amount: Decimal) -> dict[str, Any]:
    return {
        "people": ["ann"],
        "income": [{"person": "ann", "kind": "social_security", "monthly_amount": amount}],
    }


def _run(amount: Decimal, bills: list[tuple[int, Decimal]]) -> Criterion:
    expenses = [
        {"incurred_on": date(2026, 6, 1) + timedelta(days=day), "kind": "in_plan", "amount": a}
        for day, a in bills
    ]
    facts = MedicallyNeedyFacts.model_validate(
        {"income": [_income(amount)], "resources": RESOURCES, "expenses": expenses}
    )
    return Evaluator(PARAMS, DATES).evaluate(medically_needy, facts)


def _value(trace: Criterion, name: str) -> Any:
    found = trace.find(name)
    assert found is not None
    return found.value


money = st.decimals(min_value=0, max_value=5000, places=2)
bills = st.lists(st.tuples(st.integers(0, 182), money), max_size=4)


@given(income=money, more=money, owed=bills)
def test_more_income_never_lowers_the_spend_down_or_qualifies_where_less_did_not(
    income: Decimal, more: Decimal, owed: list[tuple[int, Decimal]]
) -> None:
    less, larger = _run(income, owed), _run(income + more, owed)
    assert _value(less, "spend_down") <= _value(larger, "spend_down")
    if less.outcome is Outcome.FAIL:
        assert larger.outcome is Outcome.FAIL


@given(income=money, owed=bills, extra=money)
def test_another_bill_never_delays_coverage(
    income: Decimal, owed: list[tuple[int, Decimal]], extra: Decimal
) -> None:
    before = _run(income, owed)
    after = _run(income, [*owed, (0, extra)])
    if before.outcome is Outcome.PASS:
        assert after.outcome is Outcome.PASS
        assert _value(after, "covered_from") <= _value(before, "covered_from")


def test_refused_inputs() -> None:
    with pytest.raises(ValidationError, match="each of the six"):
        MedicallyNeedyFacts.model_validate(
            {"income": [_income(Decimal(1000))] * 3, "resources": RESOURCES}
        )
    with pytest.raises(ValidationError, match="medically needy standard"):
        MedicallyNeedyFacts.model_validate(
            {"income": [_income(Decimal(1000))], "resources": {**RESOURCES, "standard": "ead"}}
        )
    with pytest.raises(ValidationError, match="used before"):
        MedicallyNeedyFacts.model_validate(
            {
                "income": [_income(Decimal(1000))],
                "resources": RESOURCES,
                "expenses": [
                    {"incurred_on": "2026-06-02", "kind": "in_plan", "amount": 5, "used_before": 6}
                ],
            }
        )
    with pytest.raises(ValidationError, match="only institutional"):
        MedicallyNeedyFacts.model_validate(
            {
                "income": [_income(Decimal(1000))],
                "resources": RESOURCES,
                "expenses": [
                    {"incurred_on": "2026-06-02", "kind": "in_plan", "amount": 5, "projected": True}
                ],
            }
        )
