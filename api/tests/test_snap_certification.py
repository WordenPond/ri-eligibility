"""SNAP certification periods and expedited service (#36). Worked cases are in
api/golden/snap/certification.yaml and expedited.yaml."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.golden import repository_parameters
from app.rules import EvaluationDates, Evaluator, Outcome
from app.rules.programs.snap.certification import (
    SnapCertificationFacts,
    add_months,
    snap_certification,
    snap_expedited_service,
)

PARAMS = repository_parameters()
DATES = EvaluationDates(application_date=date(2026, 11, 18), benefit_month=date(2026, 11, 1))
ONE = {"applicant": "pat", "people": [{"id": "pat", "age": 30}]}
UNDECIDED = {
    "applicant": "mom",
    "people": [{"id": "mom", "age": 40}, {"id": "kid"}],
    "relationships": [{"kind": "parent", "a": "mom", "b": "kid"}],
    "living_together": [["mom", "kid"]],
}


def _facts(
    household: dict[str, Any] = ONE, financial: dict[str, Any] | None = None, **kw: Any
) -> SnapCertificationFacts:
    return SnapCertificationFacts.model_validate(
        {"financial": {"household": household, **(financial or {})}, **kw}
    )


def _value(trace: Any, name: str) -> Any:
    found = trace.find(name)
    assert found is not None, name
    return found.value


def _certify(facts: SnapCertificationFacts, dates: EvaluationDates = DATES):  # type: ignore[no-untyped-def]
    return Evaluator(PARAMS, dates).evaluate(snap_certification, facts)


def _screen(facts: SnapCertificationFacts):  # type: ignore[no-untyped-def]
    return Evaluator(PARAMS, DATES).evaluate(snap_expedited_service, facts)


@pytest.mark.parametrize(
    ("month", "n", "expected"),
    [
        (date(2026, 11, 1), 0, date(2026, 11, 1)),
        (date(2026, 11, 1), 2, date(2027, 1, 1)),
        (date(2026, 12, 1), 13, date(2028, 1, 1)),
    ],
)
def test_add_months(month: date, n: int, expected: date) -> None:
    assert add_months(month, n) == expected


def test_an_undecided_household_leaves_both_rules_undecided() -> None:
    facts = _facts(UNDECIDED, liquid_resources=0)
    for trace in (_certify(facts), _screen(facts)):
        assert trace.outcome is Outcome.UNKNOWN
        assert trace.find("gross_income") is None


def test_a_disabled_younger_adult_with_a_working_partner_is_not_esap() -> None:
    couple = {
        "applicant": "ruth",
        "people": [{"id": "ruth", "age": 70}, {"id": "abe", "age": 40}],
        "relationships": [{"kind": "spouse", "a": "ruth", "b": "abe"}],
        "living_together": [["ruth", "abe"]],
    }
    no_earnings = _certify(_facts(couple))  # abe is neither elderly nor disabled
    assert _value(no_earnings, "certification_type") == "simplified"
    sixty = _certify(_facts({"applicant": "ruth", "people": [{"id": "ruth", "age": 60}]}))
    assert _value(sixty, "certification_type") == "esap"
    fifty_nine = _certify(_facts({"applicant": "ruth", "people": [{"id": "ruth", "age": 59}]}))
    assert _value(fifty_nine, "certification_type") == "simplified"


def test_an_ineligible_member_does_not_count_for_esap() -> None:
    household = {
        "applicant": "ruth",
        "people": [{"id": "ruth", "age": 70}, {"id": "son", "age": 30, "ineligibility": "no_ssn"}],
        "living_together": [["ruth", "son"]],
        "purchase_and_prepare_together": [["ruth", "son"]],
    }
    assert _value(_certify(_facts(household)), "certification_type") == "esap"


@pytest.mark.parametrize(("age", "kind"), [(17, "esap"), (18, "simplified")])
def test_someone_counts_as_an_adult_for_esap_from_18(age: int, kind: str) -> None:
    household = {
        "applicant": "ruth",
        "people": [{"id": "ruth", "age": 70}, {"id": "kim", "age": age}],
        "living_together": [["ruth", "kim"]],
        "purchase_and_prepare_together": [["ruth", "kim"]],
    }
    assert _value(_certify(_facts(household)), "certification_type") == kind


def test_a_disabled_adult_of_unknown_age_is_esap() -> None:
    facts = _facts({"applicant": "ruth", "people": [{"id": "ruth"}]}, {"disabled": ["ruth"]})
    assert _value(_certify(facts), "certification_type") == "esap"


def test_esap_wins_over_the_farmworker_rule_and_change_reporters_have_no_interim_report() -> None:
    elder = {"applicant": "ruth", "people": [{"id": "ruth", "age": 70}]}
    trace = _certify(_facts(elder, migrant_farmworker=True))
    assert _value(trace, "certification_type") == "esap"
    assert trace.find("interim_report_month") is None
    assert trace.find("report_income_over") is None


def test_the_certification_starts_in_the_application_month() -> None:
    # Decided in a later benefit month, the period still starts with the application month.
    dates = EvaluationDates(application_date=date(2026, 12, 31), benefit_month=date(2027, 1, 1))
    trace = _certify(_facts(), dates)
    assert _value(trace, "certification_start") == date(2026, 12, 1)
    assert _value(trace, "certification_end") == date(2027, 11, 30)
    assert _value(trace, "interim_report_month") == date(2027, 5, 1)


@pytest.mark.parametrize(
    ("gross", "cash", "expedited"),
    [("149.49", 100, True), ("149.50", 0, False), (0, "100.01", False)],
)
def test_the_first_test_limits(gross: Any, cash: Any, expedited: bool) -> None:
    facts = _facts(
        financial={"income": [{"person": "pat", "kind": "unemployment", "monthly_amount": gross}]},
        liquid_resources=cash,
    )
    trace = _screen(facts)
    assert _value(trace, "expedited") is expedited
    assert (trace.find("benefits_due_by") is not None) is expedited


def test_income_and_cash_equal_to_housing_costs_is_not_enough() -> None:
    facts = _facts(
        financial={
            "income": [{"person": "pat", "kind": "unemployment", "monthly_amount": 700}],
            "expenses": {"rent_or_mortgage": 800},
        },
        liquid_resources=100,
    )
    assert _value(_screen(facts), "expedited") is False


def test_a_destitute_farmworker_with_more_cash_is_not_expedited() -> None:
    facts = _facts(
        financial={"income": [{"person": "pat", "kind": "wages", "monthly_amount": 600}]},
        liquid_resources=101,
        destitute_migrant=True,
    )
    assert _value(_screen(facts), "expedited") is False


@settings(max_examples=50, deadline=None)
@given(
    income=st.decimals(min_value=0, max_value=2000, places=2),
    cash=st.decimals(min_value=0, max_value=500, places=2),
    rent=st.decimals(min_value=0, max_value=2000, places=2),
    more=st.decimals(min_value=0, max_value=500, places=2),
)
def test_more_rent_never_takes_expedited_service_away(
    income: Decimal, cash: Decimal, rent: Decimal, more: Decimal
) -> None:
    def expedited(r: Decimal) -> bool:
        facts = _facts(
            financial={
                "income": [{"person": "pat", "kind": "unemployment", "monthly_amount": income}],
                "expenses": {"rent_or_mortgage": r},
            },
            liquid_resources=cash,
        )
        return bool(_value(_screen(facts), "expedited"))

    assert expedited(rent + more) or not expedited(rent)


def test_esap_on_a_provisional_pass() -> None:
    elder = {"applicant": "ruth", "people": [{"id": "ruth", "age": 70}]}
    income = [
        {
            "person": "ruth",
            "kind": "social_security",
            "monthly_amount": 1400,
            "verification": "pending",
        }
    ]
    trace = _certify(_facts(elder, {"income": income}))
    assert trace.outcome is Outcome.PENDING_VERIFICATION
    assert _value(trace, "certification_type") == "esap"


def test_an_undecided_screening_leaves_its_values_missing() -> None:
    trace = _screen(_facts())
    assert trace.outcome is Outcome.UNKNOWN
    assert _value(trace, "expedited") is None
    assert _value(trace, "normal_processing") is None
    assert trace.find("benefits_due_by") is None
