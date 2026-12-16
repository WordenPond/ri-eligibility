"""Medicare Savings Programs (#40). Policy cases are in api/golden/msp/; these test what holds for
any income, and the inputs the rules refuse."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.golden import repository_parameters
from app.rules import Criterion, EvaluationDates, Evaluator, Outcome
from app.rules.programs.abd.income import SsiIncomeFacts
from app.rules.programs.msp.coverage import (
    GROUPS,
    MspFacts,
    MspMonthFacts,
    _without_cola,
    msp_coverage_group,
    msp_coverage_month,
)
from app.rules.programs.msp.lis import LisFacts

PARAMS = repository_parameters()
AFTER = EvaluationDates(benefit_month=date(2026, 8, 1), application_date=date(2026, 7, 10))
RANK = {**{g: n for n, g in enumerate(GROUPS)}, None: len(GROUPS)}


def _facts(social_security: int, **kw: Any) -> dict[str, Any]:
    return {
        "applicant": "ann",
        "income": {
            "people": ["ann"],
            "income": [
                {"person": "ann", "kind": "social_security", "monthly_amount": social_security}
            ],
        },
        "part_a": True,
        "otherwise_eligible_for_medicaid": False,
        "spouse_not_applying_at_home": False,
        **kw,
    }


def _month(facts: dict[str, Any], dates: EvaluationDates = AFTER) -> Criterion:
    model = MspMonthFacts.model_validate({"coverage": facts})
    return Evaluator(PARAMS, dates).evaluate(msp_coverage_month, model)


def _group(social_security: int) -> str | None:
    found = _month(_facts(social_security)).find("msp_group")
    return None if found is None else found.value


@given(
    income=st.integers(min_value=0, max_value=4000), more=st.integers(min_value=1, max_value=800)
)
def test_more_income_never_moves_to_a_group_that_pays_more(income: int, more: int) -> None:
    assert RANK[_group(income)] <= RANK[_group(income + more)]


@given(income=st.integers(min_value=0, max_value=4000))
def test_a_group_is_placed_exactly_when_the_month_passes(income: int) -> None:
    trace = _month(_facts(income))
    assert (trace.outcome is Outcome.PASS) == (_group(income) is not None)


def test_unknown_facts_leave_the_month_unknown() -> None:
    # Part A unknown: every group is undecided.
    assert _month(_facts(900, part_a=None)).outcome is Outcome.UNKNOWN
    # QDWI asks whether Part A can be bought after work.
    assert _month(_facts(900, part_a=False)).outcome is Outcome.UNKNOWN
    # Income that can't be counted yet.
    unknown = _facts(900)
    unknown["income"]["income"].append({"person": "ann", "kind": "in_kind", "monthly_amount": 100})
    assert _month(unknown).outcome is Outcome.UNKNOWN
    # QMB is known while QI waits to know whether a spouse who isn't applying is home.
    assert _group(900) == "qmb"
    assert _month(_facts(900, spouse_not_applying_at_home=None)).outcome is Outcome.PASS
    assert _month(_facts(1800, spouse_not_applying_at_home=None)).outcome is Outcome.UNKNOWN


def test_the_groups_rule_reports_eligible_and_undecided_groups() -> None:
    facts = MspFacts.model_validate(_facts(1800, otherwise_eligible_for_medicaid=None))
    trace = Evaluator(PARAMS, AFTER).evaluate(msp_coverage_group, facts)
    assert trace.outcome is Outcome.UNKNOWN
    undecided = trace.find("undecided_groups")
    assert undecided is not None and undecided.value == ["qi"]


def test_refused_inputs() -> None:
    with pytest.raises(ValidationError, match="among the people whose income"):
        MspFacts.model_validate(_facts(900, applicant="bob"))
    with pytest.raises(ValidationError, match="named in income exactly when"):
        MspFacts.model_validate(_facts(900, spouse_not_applying_at_home=True))
    spouse = _facts(900)
    spouse["income"]["ineligible_spouse"] = "bob"
    with pytest.raises(ValidationError, match="named in income exactly when"):
        MspFacts.model_validate(spouse)
    spouse["income"]["ineligible_spouse"] = None
    spouse["income"]["ineligible_parents"] = ["bob"]
    with pytest.raises(ValidationError, match="from a spouse here"):
        MspFacts.model_validate(spouse)
    with pytest.raises(ValidationError, match="title_ii_cola"):
        MspFacts.model_validate(_facts(900, title_ii_cola=-1))


def test_the_increase_comes_off_social_security_only_first_item_first() -> None:
    income = SsiIncomeFacts.model_validate(
        {
            "people": ["ann", "bob"],
            "income": [
                {"person": "ann", "kind": "wages", "monthly_amount": 500},
                {"person": "ann", "kind": "social_security", "monthly_amount": 30},
                {"person": "bob", "kind": "social_security", "monthly_amount": 900},
            ],
        }
    )
    left = [i.monthly_amount for i in _without_cola(income, Decimal(50)).income]
    assert left == [500, 0, 880]


def test_resources_of_someone_else_are_refused() -> None:
    with pytest.raises(ValidationError, match="neither applying nor the spouse"):
        MspFacts.model_validate(
            _facts(900, resources=[{"owners": ["cy"], "kind": "savings", "value": 1}])
        )


def test_extra_help_refuses_deeming_and_an_applicant_not_counted() -> None:
    income = {"people": ["ann"]}
    with pytest.raises(ValidationError, match="among the people"):
        LisFacts.model_validate({"applicant": "bob", "income": income})
    with pytest.raises(ValidationError, match="spouse's income with the applicant's"):
        LisFacts.model_validate(
            {"applicant": "ann", "income": {**income, "ineligible_spouse": "bob"}}
        )
