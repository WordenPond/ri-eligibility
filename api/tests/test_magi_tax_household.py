"""The 42 CFR 435.603(i) fallback to 26 CFR 1.36B-1(e) income (#95)."""

from datetime import date
from decimal import Decimal
from typing import Any

from app.golden import repository_parameters
from app.rules import EvaluationDates, Evaluator, Outcome
from app.rules.programs.magi.coverage import CoverageFacts, magi_coverage_group
from app.rules.programs.magi.household import FamilyGraph, HouseholdFacts, Options
from app.rules.programs.magi.income import HouseholdIncomeFacts
from app.rules.programs.magi.tax_household import magi_tax_household_income, tax_family

PARAMS = repository_parameters()
DATES = EvaluationDates(benefit_month=date(2026, 3, 1), application_date=date(2026, 2, 15))
OPTIONS = Options(19, 19, "one")


def _graph(people: list[dict[str, Any]], **kw: Any) -> FamilyGraph:
    facts = HouseholdFacts.model_validate({"applicant": people[0]["id"], "people": people, **kw})
    return FamilyGraph(facts, OPTIONS)


def test_the_tax_family_is_the_filer_a_joint_spouse_and_their_dependents() -> None:
    graph = _graph(
        [
            {"id": "kid", "expects_to_file": False, "expects_to_be_claimed_by": "mom"},
            {"id": "mom", "expects_to_file": True, "files_jointly_with": "dad"},
            {"id": "dad", "expects_to_file": True, "files_jointly_with": "mom"},
            {"id": "nana", "expects_to_file": False, "expects_to_be_claimed_by": "dad"},
            {"id": "lodger", "expects_to_file": True},
        ],
        relationships=[{"kind": "spouse", "a": "mom", "b": "dad"}],
    )
    assert tax_family(graph, "kid") == ({"mom", "dad"}, {"mom", "dad", "kid", "nana"})
    assert tax_family(graph, "mom") == ({"mom", "dad"}, {"mom", "dad", "kid", "nana"})
    assert tax_family(graph, "lodger") == ({"lodger"}, {"lodger"})


def test_no_tax_family_without_a_filer() -> None:
    graph = _graph(
        [
            {"id": "a", "expects_to_file": False},
            {"id": "b", "expects_to_file": False, "expects_to_be_claimed_by": "c"},
            {"id": "c", "expects_to_file": False},
            {
                "id": "d",
                "expects_to_file": False,
                "expects_to_be_claimed_by": "e",
                "dependency_established": False,
            },
            {"id": "e", "expects_to_file": True},
        ]
    )
    assert tax_family(graph, "a") is None
    assert tax_family(graph, "b") is None  # claimed by someone who does not file
    assert tax_family(graph, "d") is None  # 435.603(f)(5): the claim is not established


def _income(
    household: dict[str, Any], income: list[dict[str, Any]], **kw: Any
) -> HouseholdIncomeFacts:
    return HouseholdIncomeFacts.model_validate({"household": household, "income": income, **kw})


FAMILY = {
    "applicant": "mom",
    "people": [
        {"id": "mom", "age": 40, "expects_to_file": True},
        {"id": "teen", "age": 17, "expects_to_file": False, "expects_to_be_claimed_by": "mom"},
        {"id": "aunt", "age": 50, "expects_to_file": True},
    ],
    "relationships": [{"kind": "parent", "a": "mom", "b": "teen"}],
    "living_together": [["mom", "teen", "aunt"]],
}


def _run(facts: HouseholdIncomeFacts):  # type: ignore[no-untyped-def]
    return Evaluator(PARAMS, DATES).evaluate(magi_tax_household_income, facts)


def test_counts_filers_and_dependents_required_to_file_only() -> None:
    facts = _income(
        FAMILY,
        [
            {"person": "mom", "kind": "wages", "monthly_amount": 900},
            {"person": "mom", "kind": "child_support_received", "monthly_amount": 400},  # excluded
            {
                "person": "mom",
                "kind": "lump_sum",
                "monthly_amount": 5000,
                "received_this_month": False,
            },
            {"person": "mom", "kind": "lump_sum", "monthly_amount": 100},  # received this month
            {"person": "mom", "kind": "cash_support_from_claimant", "monthly_amount": 50},  # a gift
            {"person": "teen", "kind": "wages", "monthly_amount": 300},
            {"person": "aunt", "kind": "wages", "monthly_amount": 9000},  # not on mom's return
        ],
        tax_year=[{"person": "teen", "required_to_file": False}],
    )
    trace = _run(facts)
    assert trace.find("tax_household_income").value == Decimal(1000)  # type: ignore[union-attr]
    assert trace.find("tax_family_size").value == 2  # type: ignore[union-attr]
    assert trace.outcome is Outcome.PASS  # 1,000 < 1,803.33 for two
    filer_teen = _income(
        FAMILY,
        facts.model_dump()["income"],
        tax_year=[{"person": "teen", "required_to_file": True}],
    )
    assert _run(filer_teen).find("tax_household_income").value == Decimal(1300)  # type: ignore[union-attr]


def test_an_unknown_filing_requirement_leaves_the_income_unknown() -> None:
    trace = _run(_income(FAMILY, [{"person": "teen", "kind": "wages", "monthly_amount": 300}]))
    assert trace.outcome is Outcome.UNKNOWN
    assert trace.find("facts_needed").value == [
        "whether teen is expected to be required to file taxes"
    ]  # type: ignore[union-attr]


def test_exactly_100_percent_is_not_below() -> None:
    single = {"applicant": "pat", "people": [{"id": "pat", "age": 40, "expects_to_file": True}]}
    assert (
        _run(_income(single, [{"person": "pat", "kind": "wages", "monthly_amount": 1330}])).outcome
        is Outcome.FAIL
    )
    assert (
        _run(
            _income(single, [{"person": "pat", "kind": "wages", "monthly_amount": "1329.99"}])
        ).outcome
        is Outcome.PASS
    )


def test_no_tax_family_fails_and_a_failed_fallback_keeps_the_income_over() -> None:
    nonfiler = {"applicant": "pat", "people": [{"id": "pat", "age": 40, "expects_to_file": False}]}
    trace = _run(_income(nonfiler, [{"person": "pat", "kind": "wages", "monthly_amount": 100}]))
    assert trace.outcome is Outcome.FAIL
    assert trace.find("tax_family") is None
    # Over every MAGI limit, and the tax family is over 100% FPL too.
    facts = CoverageFacts.model_validate(
        {
            "income": {
                "household": FAMILY,
                "income": [
                    {"person": "mom", "kind": "wages", "monthly_amount": 9000},
                    {"person": "teen", "kind": "wages", "monthly_amount": 10},
                ],
                "tax_year": [{"person": "teen", "required_to_file": False}],
            },
            "medicare": False,
        }
    )
    over = Evaluator(PARAMS, DATES).evaluate(magi_coverage_group, facts)
    assert over.outcome is Outcome.FAIL
    assert over.find("tax_household_income").value == Decimal(9000)  # type: ignore[union-attr]
    # The groups are still decided on the MAGI income tests, which stay in the explanation.
    tests = {n.label: n.outcome for n in over.walk() if n.label.startswith("Income at or below")}
    assert tests == {f"Income at or below {pct}% FPL": Outcome.FAIL for pct in (116, 138, 253, 261)}
