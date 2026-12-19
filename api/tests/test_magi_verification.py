"""Reasonable compatibility inside a MAGI application (#43). The policy is in the golden cases
(api/golden/magi/compatibility.yaml and application.yaml); these check when it is used at all."""

from datetime import date
from decimal import Decimal

from app.golden import repository_parameters
from app.rules import Criterion, EvaluationDates, Evaluator, Outcome
from app.rules.programs.magi.application import MagiApplicationFacts, magi_application
from app.rules.programs.magi.household import HouseholdFacts
from app.rules.programs.magi.income import HouseholdIncomeFacts, IncomeItem, IncomeKind

PARAMS = repository_parameters()
DATES = EvaluationDates(
    benefit_month=date(2026, 12, 1),
    application_date=date(2026, 12, 3),
    decision_date=date(2026, 12, 17),
)


def _decide(verification: str | None, data: str) -> Criterion:
    facts = MagiApplicationFacts(
        applicant="pat",
        medicare={"pat": False},
        income=HouseholdIncomeFacts(
            household=HouseholdFacts.model_validate(
                {"applicant": "pat", "people": [{"id": "pat", "age": 40, "expects_to_file": True}]}
            ),
            income=[
                IncomeItem.model_validate(
                    {
                        "person": "pat",
                        "kind": IncomeKind.WAGES,
                        "monthly_amount": "1330",
                        "verification": verification,
                    }
                )
            ],
        ),
        income_data={"pat": Decimal(data)},
    )
    return Evaluator(PARAMS, DATES).evaluate(magi_application, facts)


def _rules(trace: Criterion) -> list[str]:
    return [node.label for node in trace.walk()]


def test_proved_income_is_not_compared_with_the_data() -> None:
    proved = _decide("verified", "2200")
    assert proved.outcome is Outcome.PASS
    assert proved.find("difference_allowed") is None
    assert proved.find("same_side_of_the_limit") is None


def test_unproved_income_is_compared_and_accepted_once_compatible() -> None:
    said = _decide("unverified", "1500")
    assert said.outcome is Outcome.PASS
    assert said.find("same_side_of_the_limit") is not None
    assert "Reasonably compatible" not in _rules(said)  # both under the limit: no 10% test
