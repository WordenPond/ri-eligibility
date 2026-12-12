"""Retroactive MAGI coverage (#31). Policy cases are in api/golden/magi/retroactive.yaml."""

from datetime import date
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.golden import repository_parameters
from app.rules import EvaluationDates, Evaluator, Outcome, RuleError
from app.rules.programs.magi.retroactive import (
    RetroactiveMonthFacts,
    magi_retroactive_month,
    months_before,
)

PARAMS = repository_parameters()
PREGNANT: dict[str, Any] = {
    "income": {
        "household": {
            "applicant": "ana",
            "people": [{"id": "ana", "age": 28, "expects_to_file": True, "expected_children": 1}],
        },
        "income": [{"person": "ana", "kind": "wages", "monthly_amount": 2000}],
    },
    "medicare": False,
}


def _run(month: date, applied: date, coverage: dict[str, Any] = PREGNANT, **kw: Any):  # type: ignore[no-untyped-def]
    facts = RetroactiveMonthFacts.model_validate({"coverage": coverage, **kw})
    dates = EvaluationDates(benefit_month=month, application_date=applied)
    return Evaluator(PARAMS, dates).evaluate(magi_retroactive_month, facts)


def test_months_before_counts_calendar_months() -> None:
    assert months_before(date(2026, 12, 1), date(2027, 1, 31)) == 1
    assert months_before(date(2026, 11, 1), date(2027, 2, 1)) == 3
    assert months_before(date(2027, 2, 1), date(2027, 2, 28)) == 0


@pytest.mark.parametrize("month", [date(2026, 3, 1), date(2026, 4, 1)])
def test_only_months_before_the_application_month_are_retroactive(month: date) -> None:
    with pytest.raises(RuleError, match="is not before the month of application 2026-03-10"):
        _run(month, date(2026, 3, 10), received_covered_services=True)


def test_the_rule_needs_both_dates() -> None:
    facts = RetroactiveMonthFacts.model_validate({"coverage": PREGNANT})
    with pytest.raises(RuleError, match="this evaluation has no benefit_month"):
        Evaluator(PARAMS, EvaluationDates(application_date=date(2026, 3, 10))).evaluate(
            magi_retroactive_month, facts
        )


def test_an_undecided_group_leaves_the_month_undecided() -> None:
    unknown_medicare = {**PREGNANT, "medicare": None}
    adult = {
        "income": {
            "household": {
                "applicant": "pat",
                "people": [{"id": "pat", "age": 40, "expects_to_file": True}],
            },
            "income": [{"person": "pat", "kind": "wages", "monthly_amount": 1000}],
        },
    }
    trace = _run(date(2026, 2, 1), date(2026, 3, 10), adult, received_covered_services=True)
    assert trace.outcome is Outcome.UNKNOWN
    assert trace.find("months_before_application") is None
    # A pregnant woman's group does not depend on Medicare, so hers is decided.
    decided = _run(
        date(2026, 2, 1), date(2026, 3, 10), unknown_medicare, received_covered_services=True
    )
    assert decided.outcome is Outcome.PASS


def test_unknown_services_leave_the_month_undecided() -> None:
    trace = _run(date(2026, 2, 1), date(2026, 3, 10))
    assert trace.outcome is Outcome.UNKNOWN


@given(back=st.integers(min_value=1, max_value=6), year=st.sampled_from([2026, 2027]))
def test_reach_is_three_months_before_2027_and_two_after(back: int, year: int) -> None:
    applied = date(year, 9, 15)
    month = date(applied.year, applied.month - back, 1)
    trace = _run(month, applied, received_covered_services=True)
    reach = 3 if year == 2026 else 2
    assert trace.outcome is (Outcome.PASS if back <= reach else Outcome.FAIL)
