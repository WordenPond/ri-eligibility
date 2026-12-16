"""Long-term services and supports (#41). Policy cases are in api/golden/ltss/; these test what
holds for every input, and the inputs refused."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.golden import repository_parameters
from app.rules import Criterion, EvaluationDates, Evaluator, Outcome
from app.rules.programs.ltss.income import LtssIncomeFacts, ltss_income
from app.rules.programs.ltss.patient_share import PatientShareFacts, patient_share
from app.rules.programs.ltss.transfers import TransferFacts, plus_months, transfer_penalty

PARAMS = repository_parameters()
SEPTEMBER = EvaluationDates(application_date=date(2026, 9, 15))
AUGUST = EvaluationDates(benefit_month=date(2026, 8, 1), service_month=date(2026, 8, 1))


def _income(amount: Decimal, setting: str = "nursing_facility", **kw: Any) -> Criterion:
    facts = LtssIncomeFacts.model_validate(
        {
            "setting": setting,
            "income": {
                "people": ["ann"],
                "income": [{"person": "ann", "kind": "social_security", "monthly_amount": amount}],
            },
            **kw,
        }
    )
    return Evaluator(PARAMS, AUGUST).evaluate(ltss_income, facts)


def _share(amount: Decimal, **kw: Any) -> Decimal:
    facts = PatientShareFacts.model_validate(
        {"setting": "nursing_facility", "income": [{"monthly_amount": amount}], **kw}
    )
    found = Evaluator(PARAMS, AUGUST).evaluate(patient_share, facts).find("patient_share")
    assert found is not None
    return Decimal(found.value)


def _penalty(value: Decimal) -> Criterion:
    facts = TransferFacts.model_validate(
        {
            "setting": "nursing_facility",
            "otherwise_eligible_from": "2026-09-01",
            "transfers": [{"transferred_on": "2025-03-10", "equity_value": value}],
        }
    )
    return Evaluator(PARAMS, SEPTEMBER).evaluate(transfer_penalty, facts)


money = st.decimals(min_value=0, max_value=30000, places=2)


@given(income=money, more=money)
def test_more_income_never_qualifies_where_less_does_not(income: Decimal, more: Decimal) -> None:
    for setting in ("nursing_facility", "home_and_community"):
        if _income(income, setting).outcome is Outcome.FAIL:
            assert _income(income + more, setting).outcome is Outcome.FAIL


@given(income=money, more=money)
def test_more_income_never_lowers_the_patient_share(income: Decimal, more: Decimal) -> None:
    spouse = {"gross_income": 1000, "shelter_costs": 1200}
    assert _share(income) <= _share(income + more)
    assert _share(income, community_spouse=spouse) <= _share(income + more, community_spouse=spouse)
    assert _share(income) <= income


@given(value=st.decimals(min_value=0, max_value=500000, places=2), more=money)
def test_a_larger_transfer_never_ends_its_penalty_sooner(value: Decimal, more: Decimal) -> None:
    def end(v: Decimal) -> date:
        found = _penalty(v).find("penalty_end")
        return date(2026, 9, 1) if found is None else found.value

    assert end(value) <= end(value + more)


def test_a_penalty_from_a_month_end_ends_on_a_shorter_month_s_last_day() -> None:
    assert plus_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert plus_months(date(2026, 1, 15), 13) == date(2027, 2, 15)


def test_a_family_of_more_than_ten_adds_to_the_limit() -> None:
    family = [{"gross_income": 0}] * 11
    # 3,075 for ten and 217 for the eleventh: the allowance takes all of a 3,292 income less $75.
    assert _share(Decimal(3292 + 75), family=family) == 0
    assert _share(Decimal(3292 + 76), family=family) == 1


def test_refused_inputs() -> None:
    with pytest.raises(ValidationError, match="own income"):
        LtssIncomeFacts.model_validate(
            {
                "setting": "nursing_facility",
                "income": {"people": ["ann"], "ineligible_spouse": "bob"},
            }
        )
    with pytest.raises(ValidationError, match="given back"):
        TransferFacts.model_validate(
            {
                "setting": "nursing_facility",
                "transfers": [
                    {
                        "transferred_on": "2025-01-01",
                        "equity_value": 100,
                        "received": 60,
                        "returned": 41,
                    }
                ],
            }
        )


@given(income=money, days=st.integers(min_value=0, max_value=31))
def test_a_month_cut_short_never_owes_more_than_a_full_one(income: Decimal, days: int) -> None:
    timing = {"admitted_on": "2026-08-01", "days_of_care": days}
    assert _share(income, timing=timing) <= _share(income)


@given(value=st.decimals(min_value=400, max_value=500000, places=2), day=st.integers(0, 400))
def test_sharing_with_a_spouse_never_lengthens_the_penalty(value: Decimal, day: int) -> None:
    def end(**kw: Any) -> date:
        facts = TransferFacts.model_validate(
            {
                "setting": "nursing_facility",
                "otherwise_eligible_from": "2026-09-01",
                "transfers": [{"transferred_on": "2025-03-10", "equity_value": value}],
                **kw,
            }
        )
        found = Evaluator(PARAMS, SEPTEMBER).evaluate(transfer_penalty, facts).find("penalty_end")
        assert found is not None
        ended: date = found.value
        return ended

    shared = date(2026, 9, 1) + timedelta(days=day)
    assert end(spouse_eligible_from=shared) <= end()
