"""Countable income under the SSI method (#38). Policy cases are in api/golden/abd/income.yaml;
these test what holds for any amounts."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.golden import repository_parameters
from app.rules import EvaluationDates, Evaluator, Outcome
from app.rules.programs.abd.income import SsiIncomeFacts, countable_income
from app.rules.programs.magi.income import IncomeKind

PARAMS = repository_parameters()
DATES = EvaluationDates(benefit_month=date(2026, 3, 1), application_date=date(2026, 3, 2))
# Kinds that always count, and how: earned, unearned with the $20, or based on need without it.
EARNED, UNEARNED, NEED = IncomeKind.WAGES, IncomeKind.SOCIAL_SECURITY, IncomeKind.TANF
amounts = st.integers(min_value=0, max_value=6000)


def _count(*items: tuple[IncomeKind, int], people: tuple[str, ...] = ("ann",)) -> Decimal:
    income: list[dict[str, Any]] = [
        {"person": people[n % len(people)], "kind": kind, "monthly_amount": amount}
        for n, (kind, amount) in enumerate(items)
    ]
    facts = SsiIncomeFacts.model_validate({"people": list(people), "income": income})
    trace = Evaluator(PARAMS, DATES).evaluate(countable_income, facts)
    assert trace.outcome is Outcome.PASS
    found = trace.find("countable_income")
    assert found is not None
    return Decimal(found.value)


@given(
    earned=amounts, unearned=amounts, need=amounts, kind=st.sampled_from([EARNED, UNEARNED, NEED])
)
def test_more_income_never_counts_as_less(
    earned: int, unearned: int, need: int, kind: IncomeKind
) -> None:
    before = _count((EARNED, earned), (UNEARNED, unearned), (NEED, need))
    after = _count((EARNED, earned), (UNEARNED, unearned), (NEED, need), (kind, 1))
    assert before <= after <= before + 1


@given(earned=amounts, unearned=amounts, need=amounts)
def test_countable_income_is_never_more_than_income_nor_below_zero(
    earned: int, unearned: int, need: int
) -> None:
    counted = _count((EARNED, earned), (UNEARNED, unearned), (NEED, need))
    assert 0 <= counted <= earned + unearned + need
    assert counted >= need  # income based on need is never reduced


@given(earned=amounts, unearned=amounts)
def test_a_couple_counts_what_one_person_with_the_same_income_would(
    earned: int, unearned: int
) -> None:
    alone = _count((EARNED, earned), (UNEARNED, unearned))
    couple = _count((EARNED, earned), (UNEARNED, unearned), people=("ann", "bob"))
    assert alone == couple


def test_refused_inputs() -> None:
    with pytest.raises(ValidationError, match="not applying: cy"):
        SsiIncomeFacts.model_validate(
            {"people": ["ann"], "income": [{"person": "cy", "kind": "wages", "monthly_amount": 1}]}
        )
    with pytest.raises(ValidationError, match="two different people"):
        SsiIncomeFacts.model_validate({"people": ["ann", "ann"]})
    with pytest.raises(ValidationError, match="people"):
        SsiIncomeFacts.model_validate({"people": ["ann", "bob", "cy"]})
    assert _count() == 0
