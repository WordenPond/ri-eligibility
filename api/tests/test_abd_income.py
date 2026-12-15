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


def _with(person: dict[str, Any], *items: tuple[IncomeKind, int]) -> Any:
    income = [{"person": "ann", "kind": k, "monthly_amount": a} for k, a in items]
    facts = SsiIncomeFacts.model_validate(
        {"people": ["ann"], "income": income, "person_facts": [{"person": "ann", **person}]}
    )
    return Evaluator(PARAMS, DATES).evaluate(countable_income, facts)


@given(
    earned=amounts,
    unearned=amounts,
    expense=st.integers(min_value=0, max_value=3000),
    which=st.sampled_from(
        ["impairment_related_work_expenses", "blind_work_expenses", "pass_earned", "pass_unearned"]
    ),
)
def test_an_exclusion_never_counts_more(
    earned: int, unearned: int, expense: int, which: str
) -> None:
    person = {"age": 50, "blind": True, "disabled": True}
    items = ((EARNED, earned), (UNEARNED, unearned))
    before = _with(person, *items).find("countable_income")
    after = _with({**person, which: expense}, *items).find("countable_income")
    assert before is not None and after is not None
    assert 0 <= Decimal(after.value) <= Decimal(before.value)


def test_who_an_exclusion_is_for() -> None:
    def earned(**person: Any) -> Any:
        found = _with(person, (EARNED, 1000)).find("countable_earned")
        return None if found is None else Decimal(found.value)

    # Not blind or disabled: no work expenses or plan.
    assert earned(age=50, impairment_related_work_expenses=100, pass_earned=100) == Decimal(
        "457.50"
    )
    # 65 or older, without SSI the month before.
    assert earned(age=70, disabled=True, impairment_related_work_expenses=100) == Decimal("457.50")
    # The student exclusion needs the age of someone neither blind nor disabled.
    trace = _with({"regularly_attending_school": True}, (EARNED, 1000))
    assert trace.outcome is Outcome.UNKNOWN
    needed = trace.find("facts_needed")
    assert needed is not None and needed.value == ["ann's age"]
    # Child support of someone who isn't a child counts in full.
    adult = _with({"age": 30}, (IncomeKind.CHILD_SUPPORT_RECEIVED, 300)).find("countable_income")
    assert adult is not None and Decimal(adult.value) == 280


def test_refused_person_facts() -> None:
    with pytest.raises(ValidationError, match="one set of person facts per person"):
        SsiIncomeFacts.model_validate(
            {"people": ["ann"], "person_facts": [{"person": "ann"}, {"person": "ann"}]}
        )
    with pytest.raises(ValidationError, match="not applying: cy"):
        SsiIncomeFacts.model_validate({"people": ["ann"], "person_facts": [{"person": "cy"}]})


def _deemed(deemor: str, earned: int, unearned: int, children: int = 0) -> Decimal:
    """Countable income of ann (a child of 10 when deemed from a parent) with bob's income."""
    facts: dict[str, Any] = {
        "people": ["ann"],
        "income": [
            {"person": "ann", "kind": UNEARNED, "monthly_amount": 300},
            {"person": "bob", "kind": EARNED, "monthly_amount": earned},
            {"person": "bob", "kind": UNEARNED, "monthly_amount": unearned},
        ],
        "ineligible_children": [{"person": f"c{n}", "own_income": 0} for n in range(children)],
    }
    if deemor == "spouse":
        facts["ineligible_spouse"] = "bob"
    else:
        facts["ineligible_parents"] = ["bob"]
        facts["person_facts"] = [{"person": "ann", "age": 10, "child": True}]
    trace = Evaluator(PARAMS, DATES).evaluate(
        countable_income, SsiIncomeFacts.model_validate(facts)
    )
    assert trace.outcome is Outcome.PASS
    found = trace.find("countable_income")
    assert found is not None
    return Decimal(found.value)


@given(
    deemor=st.sampled_from(["spouse", "parent"]),
    earned=amounts,
    unearned=amounts,
    more=st.sampled_from(["earned", "unearned"]),
    children=st.integers(min_value=0, max_value=2),
)
def test_more_income_of_a_spouse_or_parent_never_counts_as_less(
    deemor: str, earned: int, unearned: int, more: str, children: int
) -> None:
    before = _deemed(deemor, earned, unearned, children)
    after = _deemed(deemor, earned + (more == "earned"), unearned + (more == "unearned"), children)
    assert before <= after
    # A child at home never adds to what is deemed.
    assert _deemed(deemor, earned, unearned, children + 1) <= before


def test_refused_deeming() -> None:
    def refused(match: str, **facts: Any) -> None:
        with pytest.raises(ValidationError, match=match):
            SsiIncomeFacts.model_validate({"people": ["ann"], **facts})

    refused("deemed to one applicant", people=["ann", "cy"], ineligible_spouse="bob")
    refused("not both", ineligible_spouse="bob", ineligible_parents=["dee"])
    refused("one place", ineligible_spouse="ann")
    refused("one place", ineligible_spouse="bob", ineligible_children=[{"person": "bob"}])
    refused("not applying: dee", income=[{"person": "dee", "kind": "wages", "monthly_amount": 1}])
