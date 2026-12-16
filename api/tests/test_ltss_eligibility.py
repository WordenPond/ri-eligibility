"""What the LTSS eligibility rules refuse, and looking at another month from a rule (#231). The
cases themselves are in api/golden/ltss/otherwise_eligible.yaml and application.yaml."""

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from app.golden import repository_parameters
from app.params import Citation
from app.rules import (
    Criterion,
    EvaluationDates,
    Evaluator,
    Outcome,
    Program,
    RelevantDate,
    RuleContext,
    RuleRegistry,
    rule,
)
from app.rules.programs.ltss.eligibility import (
    LtssApplicationFacts,
    LtssFacts,
    age_at_end,
    ltss_application,
)

ANN: dict[str, Any] = {
    "applicant": "ann",
    "setting": "nursing_facility",
    "income": {"people": ["ann"]},
    "resources": {"people": ["ann"], "standard": "ltss"},
}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"income": {"people": ["bo"]}}, "the one person"),
        ({"resources": {"people": ["ann"], "standard": "ead"}}, "LTSS resource standard"),
    ],
)
def test_what_the_month_rule_refuses(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        LtssFacts.model_validate(ANN | change)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"community_spouse": "ann"}, "isn't the applicant"),
        (
            {"income": [{"person": "bo", "type": "wages", "amount": 1, "frequency": "monthly"}]},
            "neither applying",
        ),
        ({"retroactive_from": "2026-09-02"}, "first day of a month"),
        (
            {
                "community_spouse": "bo",
                "spouse_income": [
                    {"person": "cy", "type": "wages", "amount": 1, "frequency": "monthly"}
                ],
            },
            "the community spouse's income",
        ),
    ],
)
def test_what_the_application_rule_refuses(change: dict[str, Any], message: str) -> None:
    facts = {"applicant": "ann", "setting": "nursing_facility"} | change
    with pytest.raises(ValidationError, match=message):
        LtssApplicationFacts.model_validate(facts)


def test_age_is_on_the_last_day_of_the_month() -> None:
    assert age_at_end(date(1961, 12, 31), date(2026, 12, 1)) == 65
    assert age_at_end(date(1961, 12, 31), date(2026, 11, 1)) == 64
    assert age_at_end(None, date(2026, 11, 1)) is None


def test_a_rule_can_look_at_another_month() -> None:
    registry = RuleRegistry()
    cite = Citation(source="test", url="https://example.org")

    @rule(
        id="test.month",
        version=1,
        program=Program.COMMON,
        citation=cite,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.BENEFIT_MONTH,
        registry=registry,
    )
    def month(ctx: RuleContext, _: None) -> Criterion:
        """The month"""
        return ctx.establish("The month", ctx.input("month", ctx.on, "derived"))

    @rule(
        id="test.earlier",
        version=1,
        program=Program.COMMON,
        citation=cite,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.APPLICATION_DATE,
        registry=registry,
    )
    def earlier(ctx: RuleContext, _: None) -> Criterion:
        """Earlier"""
        return ctx.apply_in_month(date(2026, 9, 1), month, None)

    dates = EvaluationDates(benefit_month=date(2026, 12, 1), application_date=date(2026, 12, 3))
    decided = Evaluator(repository_parameters(), dates, registry).evaluate(earlier, None)
    found = decided.find("month")
    assert found is not None and found.value == date(2026, 9, 1)


def test_another_month_moves_the_month_of_service_too() -> None:
    registry = RuleRegistry()
    cite = Citation(source="test", url="https://example.org")

    @rule(
        id="test.served",
        version=1,
        program=Program.COMMON,
        citation=cite,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.SERVICE_MONTH,
        registry=registry,
    )
    def served(ctx: RuleContext, _: None) -> Criterion:
        """The month of service"""
        return ctx.establish("The month", ctx.input("served", ctx.on, "derived"))

    @rule(
        id="test.earlier_service",
        version=1,
        program=Program.COMMON,
        citation=cite,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.APPLICATION_DATE,
        registry=registry,
    )
    def earlier(ctx: RuleContext, _: None) -> Criterion:
        """Earlier"""
        return ctx.apply_in_month(date(2026, 9, 1), served, None)

    dates = EvaluationDates(
        benefit_month=date(2026, 12, 1),
        service_month=date(2026, 12, 1),
        application_date=date(2026, 12, 3),
    )
    decided = Evaluator(repository_parameters(), dates, registry).evaluate(earlier, None)
    found = decided.find("served")
    assert found is not None and found.value == date(2026, 9, 1)


def test_a_month_not_covered_has_no_share() -> None:
    """The share is worked out only for a month that is covered, or may be once proved."""
    facts = LtssApplicationFacts.model_validate(
        {
            "applicant": "ann",
            "setting": "nursing_facility",
            "level_of_care": "preventive",
            "level_verification": "verified",
            "born": "1950-03-01",
            "medicare": True,
            "income": [
                {
                    "person": "ann",
                    "type": "pension",
                    "amount": 2000,
                    "frequency": "monthly",
                    "verification": "verified",
                }
            ],
            "share": {"ssi_1619b": False, "dependent_family": False, "admitted_on": "2026-11-01"},
        }
    )
    dates = EvaluationDates(
        benefit_month=date(2026, 12, 1),
        service_month=date(2026, 12, 1),
        application_date=date(2026, 12, 3),
    )
    decided = Evaluator(repository_parameters(), dates).evaluate(ltss_application, facts)
    assert decided.outcome is Outcome.FAIL
    assert decided.find("patient_share") is None
