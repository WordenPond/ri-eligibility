"""SNAP allotment (#34). Worked cases are in api/golden/snap/allotment.yaml."""

import dataclasses
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.golden import repository_parameters
from app.params import ParameterSet
from app.rules import EvaluationDates, Evaluator, Outcome, RuleError
from app.rules.programs.snap.benefit import SnapBenefitFacts, prorated, snap_allotment

PARAMS = repository_parameters()
NOV = date(2026, 11, 1)
ONE = {"applicant": "pat", "people": [{"id": "pat", "age": 40}]}


def _run(dates: EvaluationDates | None = None, initial: bool = False, **financial: Any):  # type: ignore[no-untyped-def]
    facts = SnapBenefitFacts.model_validate(
        {
            "financial": {"household": ONE, "countable_resources": 0, **financial},
            "initial_month": initial,
        }
    )
    return Evaluator(PARAMS, dates or EvaluationDates(benefit_month=NOV)).evaluate(
        snap_allotment, facts
    )


def _value(trace: Any, name: str) -> Any:
    found = trace.find(name)
    assert found is not None, name
    return found.value


@pytest.mark.parametrize(
    ("day", "expected"),
    [(1, 713), (15, 380), (16, 356), (30, 23), (31, 23)],  # 713 x (31 - day) / 30, rounded down
)
def test_proration_over_a_standard_30_day_month(day: int, expected: int) -> None:
    assert prorated(Decimal(713), date(2026, 12, day), 30) == expected


def test_the_monthly_allotment_without_an_initial_month() -> None:
    trace = _run(income=[{"person": "pat", "kind": "unemployment", "monthly_amount": 1000}])
    assert _value(trace, "monthly_allotment") == 71  # 306 - ceil(0.3 x 783)
    assert trace.find("initial_month_allotment") is None


def test_an_initial_month_applied_for_in_an_earlier_month_is_not_prorated() -> None:
    dates = EvaluationDates(benefit_month=date(2026, 12, 1), application_date=date(2026, 11, 20))
    trace = _run(
        dates,
        initial=True,
        income=[{"person": "pat", "kind": "unemployment", "monthly_amount": 1000}],
    )
    assert _value(trace, "initial_month_allotment") == 71
    assert _value(trace, "issued_with_next_month") is False


def test_an_application_on_the_15th_is_not_combined() -> None:
    dates = EvaluationDates(benefit_month=NOV, application_date=date(2026, 11, 15))
    trace = _run(dates, initial=True)
    assert _value(trace, "initial_month_allotment") == 163  # 306 x 16 / 30 = 163.2
    assert _value(trace, "issued_with_next_month") is False


def test_the_minimum_benefit_does_not_apply_in_the_initial_month() -> None:
    dates = EvaluationDates(benefit_month=NOV, application_date=date(2026, 11, 1))
    trace = _run(
        dates,
        initial=True,
        income=[{"person": "pat", "kind": "unemployment", "monthly_amount": 1240}],
    )
    assert _value(trace, "monthly_allotment") == 24
    assert _value(trace, "initial_month_allotment") == 0
    assert trace.outcome is Outcome.PASS


def test_exactly_ten_dollars_is_issued() -> None:
    dates = EvaluationDates(benefit_month=NOV, application_date=date(2026, 11, 30))
    trace = _run(
        dates,
        initial=True,
        income=[{"person": "pat", "kind": "unemployment", "monthly_amount": 783}],
    )
    # Net 566; 306 - 170 = 136; 136 / 30 = 4.53, so nothing. The maximum on the 30th is 10.20.
    assert _value(trace, "initial_month_allotment") == 0
    assert _value(_run(dates, initial=True), "initial_month_allotment") == 10


def test_an_initial_month_needs_the_application_date() -> None:
    with pytest.raises(RuleError, match="application_date"):
        _run(initial=True)


def test_undecided_tests_leave_the_allotment_undecided() -> None:
    trace = _run(countable_resources=None)
    assert trace.outcome is Outcome.UNKNOWN
    assert trace.find("monthly_allotment") is None


def test_a_two_person_household_gets_the_minimum() -> None:
    two = {
        "applicant": "pat",
        "people": [{"id": "pat", "age": 40}, {"id": "sam", "age": 41}],
        "relationships": [{"kind": "spouse", "a": "pat", "b": "sam"}],
        "living_together": [["pat", "sam"]],
    }
    trace = _run(
        household=two,
        income=[{"person": "pat", "kind": "ssi", "monthly_amount": 3000}],
        categorical="all_assistance",
    )
    assert _value(trace, "monthly_allotment") == 24
    assert trace.outcome is Outcome.PASS


def test_households_of_eighteen_or_more_are_capped() -> None:
    people = [{"id": f"p{i}", "age": 30} for i in range(19)]
    household = {
        "applicant": "p0",
        "people": people,
        "living_together": [[p["id"] for p in people]],
        "purchase_and_prepare_together": [[p["id"] for p in people]],
    }
    trace = _run(household=household)
    assert _value(trace, "maximum_allotment") == 3887


@settings(max_examples=60, deadline=None)
@given(
    income=st.decimals(min_value=0, max_value=1500, places=2),
    more=st.decimals(min_value=0, max_value=500, places=2),
    day=st.integers(min_value=1, max_value=30),
)
def test_more_income_never_raises_the_allotment(income: Decimal, more: Decimal, day: int) -> None:
    dates = EvaluationDates(benefit_month=NOV, application_date=date(2026, 11, day))

    def allotment(amount: Decimal) -> tuple[Decimal, Decimal]:
        trace = _run(
            dates,
            initial=True,
            income=[{"person": "pat", "kind": "unemployment", "monthly_amount": amount}],
        )
        if trace.outcome is Outcome.FAIL:
            return Decimal(0), Decimal(0)
        return _value(trace, "monthly_allotment"), _value(trace, "initial_month_allotment")

    low, high = allotment(income), allotment(income + more)
    assert high[0] <= low[0]
    assert high[1] <= low[1]
    assert (
        low[1] <= low[0] or low[0] == 24
    )  # prorated never exceeds the month (but for the minimum)


def test_a_provisional_pass_still_computes_the_allotment() -> None:
    trace = _run(
        income=[
            {
                "person": "pat",
                "kind": "unemployment",
                "monthly_amount": 1000,
                "verification": "pending",
            }
        ]
    )
    assert trace.outcome is Outcome.PENDING_VERIFICATION
    assert _value(trace, "monthly_allotment") == 71


def test_the_minimum_benefit_rounds_to_the_nearest_dollar() -> None:
    values = [
        dataclasses.replace(v, value={**v.value, "1": Decimal(307)})
        if v.parameter_id == "snap.allotment.maximum" and v.start == date(2026, 10, 1)
        else v
        for v in PARAMS.values()
    ]
    facts = SnapBenefitFacts.model_validate(
        {"financial": {"household": ONE, "countable_resources": 0}}
    )
    trace = Evaluator(
        ParameterSet(values, allow_drafts=True), EvaluationDates(benefit_month=NOV)
    ).evaluate(snap_allotment, facts)
    assert _value(trace, "minimum_benefit") == 25  # 8% of 307 = 24.56
