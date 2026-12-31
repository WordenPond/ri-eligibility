"""Medically needy children, pregnant people and parents (#227). Policy cases are in
api/golden/family/; these test what holds for every input, and the inputs refused."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.golden import repository_parameters
from app.rules import Criterion, EvaluationDates, Evaluator, Outcome
from app.rules.programs.family.income import NEEDS_BASIS, FamilyIncomeFacts
from app.rules.programs.family.medically_needy import (
    FamilyMedicallyNeedyFacts,
    family_medically_needy,
)
from app.rules.programs.family.unit import FamilyFacts
from app.rules.programs.magi.income import IncomeKind

PARAMS = repository_parameters()
DATES = EvaluationDates(application_date=date(2026, 6, 10), benefit_month=date(2026, 6, 1))


def _family(applicant: str = "ben", children: int = 1) -> dict[str, Any]:
    names = ["ben", "cal", "dot", "eli"][:children]
    return {
        "household": {
            "applicant": applicant,
            "people": [{"id": "ann", "age": 35}, *({"id": n, "age": 8} for n in names)],
            "relationships": [{"kind": "parent", "a": "ann", "b": n} for n in names],
            "living_together": [["ann", *names]],
        }
    }


def _run(
    wages: Decimal,
    *,
    family: dict[str, Any] | None = None,
    care: Decimal = Decimal(0),
    bill: Decimal = Decimal(0),
    kind: str = "wages",
) -> Criterion:
    facts = FamilyMedicallyNeedyFacts.model_validate(
        {
            "family": family or _family(),
            "months": [
                {
                    "income": [{"person": "ann", "kind": kind, "monthly_amount": wages}],
                    "dependent_care": [{"person": "ben", "monthly_amount": care}],
                }
            ],
            "expenses": [{"incurred_on": "2026-07-01", "kind": "in_plan", "amount": bill}],
        }
    )
    return Evaluator(PARAMS, DATES).evaluate(family_medically_needy, facts)


def _value(trace: Criterion, name: str) -> Any:
    found = trace.find(name)
    assert found is not None
    return found.value


money = st.decimals(min_value=0, max_value=20000, places=2)


@given(wages=money, more=money, bill=money)
def test_more_income_never_lowers_the_spend_down_or_qualifies(
    wages: Decimal, more: Decimal, bill: Decimal
) -> None:
    less, larger = _run(wages, bill=bill), _run(wages + more, bill=bill)
    assert _value(less, "spend_down") <= _value(larger, "spend_down")
    if less.outcome is Outcome.FAIL:
        assert larger.outcome is Outcome.FAIL


@given(wages=money, care=money, children=st.integers(1, 3))
def test_care_costs_and_another_child_never_raise_the_spend_down(
    wages: Decimal, care: Decimal, children: int
) -> None:
    base = _value(_run(wages, family=_family(children=children)), "spend_down")
    paid = _run(wages, family=_family(children=children), care=care)
    bigger = _run(wages, family=_family(children=children + 1))
    assert _value(paid, "spend_down") <= base
    assert _value(bigger, "spend_down") <= base


@given(amount=money, kind=st.sampled_from(["wages", "social_security", "child_support_received"]))
def test_nobody_has_more_to_spend_down_than_by_either_method(amount: Decimal, kind: str) -> None:
    for applicant in ("ben", "ann"):
        trace = _run(amount, kind=kind, family=_family(applicant))
        ssi, afdc = _value(trace, "spend_down_ssi"), _value(trace, "spend_down_afdc")
        assert _value(trace, "spend_down") == min(ssi, afdc)
        assert _value(trace, f"spend_down_{_value(trace, 'method')}") == min(ssi, afdc)


def test_the_treatment_covers_every_kind_of_income_the_rule_takes() -> None:
    table = PARAMS.get("family.income.treatment", date(2026, 6, 1))
    taken = set(IncomeKind) - {IncomeKind.IN_KIND}
    assert isinstance(table.value, dict)
    assert set(table.value) == {k.value for k in taken}
    assert {table.text(k.value) for k in taken} == {
        "earned",
        "unearned",
        "child_support",
        "excluded",
    }


def test_the_kinds_that_have_to_say_whether_they_are_based_on_need() -> None:
    table = PARAMS.get("abd.income.treatment", date(2026, 6, 1))
    assert isinstance(table.value, dict)
    assert {k for k, how in table.value.items() if how == "depends_on_need"} == {
        k.value for k in NEEDS_BASIS
    }


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"cares_for": ["zoe"]}, "zoe"),
        ({"gets_ssi": ["zoe"]}, "zoe"),
        ({"also_applying": ["zoe"]}, "zoe"),
        ({"magi_eligible": ["ben"]}, "not one of the others"),
        ({"step_relationships": [{"parent": "ben", "child": "ann"}]}, "also listed as a parent"),
    ],
)
def test_a_family_that_does_not_fit_together_is_refused(
    change: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        FamilyFacts.model_validate(_family() | change)


@pytest.mark.parametrize(
    ("month", "message"),
    [
        ({"income": [{"person": "zoe", "kind": "wages", "monthly_amount": 1}]}, "zoe"),
        ({"dependent_care": [{"person": "zoe", "monthly_amount": 1}]}, "zoe"),
        ({"dependent_care": [{"person": "ben", "monthly_amount": 1}] * 2}, "one cost of care"),
        ({"income": [{"person": "ann", "kind": "in_kind", "monthly_amount": 1}]}, "goods or"),
        ({"income": [{"person": "ann", "kind": "ssi", "monthly_amount": 1}]}, "gets_ssi"),
        (
            {"income": [{"person": "ann", "kind": "veterans_benefits", "monthly_amount": 1}]},
            "based_on_need",
        ),
    ],
)
def test_a_month_that_cannot_be_counted_is_refused(month: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        FamilyIncomeFacts.model_validate({"family": _family(), "month": month})


def test_months_and_lump_sums_refused() -> None:
    with pytest.raises(ValidationError, match="each of the six"):
        FamilyMedicallyNeedyFacts.model_validate({"family": _family(), "months": [{}] * 3})
    lump = {"income": [{"person": "ann", "kind": "lump_sum", "monthly_amount": 900}]}
    with pytest.raises(ValidationError, match="lump sum"):
        FamilyMedicallyNeedyFacts.model_validate({"family": _family(), "months": [lump]})
    six = FamilyMedicallyNeedyFacts.model_validate(
        {"family": _family(), "months": [lump, *[{}] * 5]}
    )
    assert len(six.months) == 6


def test_more_parents_than_the_rules_know_are_refused() -> None:
    names = ["ann", "bea", "cy"]
    family = {
        "household": {
            "applicant": "ben",
            "people": [{"id": "ben", "age": 8}, *({"id": n, "age": 40} for n in names)],
            "relationships": [{"kind": "parent", "a": n, "b": "ben"} for n in names],
            "living_together": [["ben", *names]],
        }
    }
    with pytest.raises(ValidationError, match="two parents"):
        FamilyFacts.model_validate(family)
    step = [{"parent": "cy", "child": "ben"}]
    assert FamilyFacts.model_validate(family | {"step_relationships": step})
