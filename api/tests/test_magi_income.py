"""MAGI household income (42 CFR 435.603(d), (e); #29).

The golden cases in api/golden/magi/income.yaml cover the policy; these tests cover the filing
requirement against IRS Publication 501's tables, refusals and edge paths.
"""

import dataclasses
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.golden import repository_parameters
from app.params import ParameterError, ParameterSet
from app.rules import EvaluationDates, Evaluator, Outcome, RuleError, parameters_used
from app.rules.programs.magi.household import magi_household
from app.rules.programs.magi.income import (
    FamilySize,
    HouseholdIncomeFacts,
    IncomeItem,
    IncomeKind,
    TaxYear,
    magi_household_income,
    poverty_guideline,
    required_to_file,
)

PARAMS = repository_parameters()
DATES = EvaluationDates(benefit_month=date(2026, 3, 1), application_date=date(2026, 2, 15))


def _amounts(year: int):  # type: ignore[no-untyped-def]
    return PARAMS.get("federal.irs.filing_requirement", date(year, 6, 1))


def _exemption(year: int) -> Decimal:
    return PARAMS.get("federal.irs.personal_exemption", date(year, 6, 1)).number()


def _files(year: int, earned: int, unearned: int, **kw: object) -> bool | None:
    entry = TaxYear(
        person="x",
        expected_annual_earned=Decimal(earned),
        expected_annual_unearned=Decimal(unearned),
    )
    options = {"dependent": True, "married": False, "age": 16, **kw}
    return required_to_file(
        entry,
        amounts=_amounts(year),
        exemption=_exemption(year),
        **options,  # type: ignore[arg-type]
    )


# IRS Publication 501, Table 2 (single dependents) and Table 1 (single filers), as printed.
@pytest.mark.parametrize(
    ("year", "earned", "unearned", "expected"),
    [
        (2024, 0, 1300, False),  # "unearned income was more than $1,300"
        (2024, 0, 1301, True),
        (2024, 14600, 0, False),  # "earned income was more than $14,600"
        (2024, 14601, 0, True),
        (2024, 1000, 1000, True),  # gross 2,000 > larger of 1,300 or 1,000 + 450
        (2024, 1000, 450, False),  # gross 1,450 is not more than 1,450
        (2025, 0, 1350, False),
        (2025, 0, 1351, True),
        (2025, 15750, 0, False),
        (2025, 15751, 0, True),
        (2025, 15000, 1000, True),  # gross 16,000 > 15,300 + 450 = 15,750
        (2025, 15500, 300, True),  # earned counted "up to $15,300": 15,800 > 15,750
        (2025, 15500, 249, False),
        (2026, 16100, 0, False),  # Rev. Proc. 2025-32: $16,100
        (2026, 16101, 0, True),
    ],
)
def test_the_dependent_filing_requirement_matches_publication_501(
    year: int, earned: int, unearned: int, expected: bool
) -> None:
    assert _files(year, earned, unearned) is expected


# IRS Publication 501, Table 1, single under 65: before 2018 the threshold is the standard
# deduction plus the personal exemption; from 2018 the exemption is $0 (26 USC 151(d)(5)).
@pytest.mark.parametrize(
    ("year", "gross", "expected"),
    [
        (2014, 10149, False),  # "at least $10,150"
        (2014, 10150, True),
        (2017, 10399, False),  # "at least $10,400"
        (2017, 10400, True),
        (2018, 11999, False),  # "at least $12,000"
        (2018, 12000, True),
    ],
)
def test_the_single_filing_requirement_counts_the_exemption_until_2018(
    year: int, gross: int, expected: bool
) -> None:
    assert _files(year, gross, 0, dependent=False, age=40) is expected


def test_age_blindness_independence_and_marriage() -> None:
    # 2025 Table 2, 65 or older: unearned more than $3,350 ($5,350 if also blind).
    assert _files(2025, 0, 3350, age=70) is False
    assert _files(2025, 0, 3351, age=70) is True
    blind = TaxYear(
        person="x",
        expected_annual_earned=Decimal(0),
        expected_annual_unearned=Decimal(5351),
        blind=True,
    )
    assert required_to_file(
        blind,
        dependent=True,
        married=False,
        age=70,
        amounts=_amounts(2025),
        exemption=_exemption(2025),
    )
    assert not required_to_file(
        blind.model_copy(update={"expected_annual_unearned": Decimal(5350)}),
        dependent=True,
        married=False,
        age=70,
        amounts=_amounts(2025),
        exemption=_exemption(2025),
    )
    # Table 1, single: at least $15,750 (under 65) or $17,750 (65 or older) in 2025.
    assert _files(2025, 15749, 0, dependent=False) is False
    assert _files(2025, 15000, 750, dependent=False) is True
    assert _files(2025, 17749, 0, dependent=False, age=65) is False
    assert _files(2025, 17750, 0, dependent=False, age=65) is True
    # What cannot be told from the facts is left undecided.
    assert _files(2025, 0, 0, married=True) is None
    assert (
        required_to_file(
            None,
            dependent=True,
            married=False,
            age=10,
            amounts=_amounts(2025),
            exemption=_exemption(2025),
        )
        is None
    )
    partial = TaxYear(person="x", expected_annual_earned=Decimal(1))
    assert (
        required_to_file(
            partial,
            dependent=True,
            married=False,
            age=10,
            amounts=_amounts(2025),
            exemption=_exemption(2025),
        )
        is None
    )
    told = TaxYear(person="x", required_to_file=True)
    assert required_to_file(
        told,
        dependent=True,
        married=True,
        age=None,
        amounts=_amounts(2025),
        exemption=_exemption(2025),
    )


@given(
    earned=st.integers(min_value=0, max_value=40000),
    unearned=st.integers(min_value=0, max_value=40000),
    more=st.integers(min_value=1, max_value=5000),
    dependent=st.booleans(),
)
def test_more_income_never_removes_a_filing_requirement(
    earned: int, unearned: int, more: int, dependent: bool
) -> None:
    before = _files(2026, earned, unearned, dependent=dependent)
    assert before is not None
    if before:
        assert _files(2026, earned + more, unearned, dependent=dependent)
        assert _files(2026, earned, unearned + more, dependent=dependent)


def _facts(**kw: object) -> HouseholdIncomeFacts:
    household = {"applicant": "pat", "people": [{"id": "pat", "age": 40, "expects_to_file": False}]}
    return HouseholdIncomeFacts.model_validate({"household": household, **kw})


def test_refused_inputs() -> None:
    with pytest.raises(ValidationError, match="not among the people: sam"):
        _facts(income=[{"person": "sam", "kind": "wages", "monthly_amount": 1}])
    with pytest.raises(ValidationError, match="one tax-year entry per person"):
        _facts(tax_year=[{"person": "pat"}, {"person": "pat"}])
    with pytest.raises(ValidationError, match="monthly_amount"):
        _facts(income=[{"person": "pat", "kind": "wages", "monthly_amount": -1}])
    with pytest.raises(ValidationError, match="kind"):
        _facts(income=[{"person": "pat", "kind": "bitcoin", "monthly_amount": 1}])


def test_every_income_kind_has_a_treatment() -> None:
    treatment = PARAMS.get("magi.income.treatment", date(2026, 1, 1))
    assert isinstance(treatment.value, dict)
    assert set(treatment.value) == {k.value for k in IncomeKind}
    assert set(treatment.value.values()) == {
        "counted",
        "excluded",
        "month_received",
        "state_option",
    }


def test_an_unknown_household_leaves_income_unknown_and_people_outside_are_ignored() -> None:
    facts = HouseholdIncomeFacts.model_validate(
        {
            "household": {"applicant": "pat", "people": [{"id": "pat"}, {"id": "lee", "age": 30}]},
            "income": [{"person": "pat", "kind": "wages", "monthly_amount": 100}],
        }
    )
    trace = Evaluator(PARAMS, DATES).evaluate(magi_household_income, facts)
    assert trace.outcome is Outcome.UNKNOWN
    (body,) = trace.children  # the rule title wraps what the rule returns
    assert [c.label for c in body.children] == ["MAGI household and family size"]
    assert trace.find("household_income") is None
    roommates = _facts(
        household={
            "applicant": "pat",
            "people": [
                {"id": "pat", "age": 40, "expects_to_file": False},
                {"id": "lee", "age": 30},
            ],
            "living_together": [["pat", "lee"]],
        },
        income=[
            {"person": "pat", "kind": "wages", "monthly_amount": 100},
            {"person": "lee", "kind": "wages", "monthly_amount": 5000},  # not in pat's household
        ],
    )
    result = Evaluator(PARAMS, DATES).evaluate(magi_household_income, roommates)
    assert result.find("household_income").value == Decimal(100)  # type: ignore[union-attr]
    assert result.find("income[1]") is None


def test_a_child_of_unknown_age_living_with_a_parent_needs_the_age() -> None:
    facts = _facts(
        household={
            "applicant": "mom",
            "people": [
                {"id": "mom", "age": 35, "expects_to_file": False},
                {"id": "kid", "expects_to_file": False},
            ],
            "relationships": [{"kind": "parent", "a": "mom", "b": "kid"}],
            "living_together": [["mom", "kid"]],
        },
        income=[{"person": "kid", "kind": "wages", "monthly_amount": 10}],
    )
    trace = Evaluator(PARAMS, DATES).evaluate(magi_household_income, facts)
    assert trace.outcome is Outcome.UNKNOWN
    needed = trace.find("facts_needed")
    assert needed is not None and needed.value == ["age of kid"]


def test_the_explanation_lists_each_item_and_the_guideline_used() -> None:
    facts = _facts(
        income=[
            {"person": "pat", "kind": "wages", "monthly_amount": "1000.50"},
            {"person": "pat", "kind": "tanf", "monthly_amount": 300},
            {"person": "pat", "kind": "cash_support_from_claimant", "monthly_amount": 50},
        ]
    )
    trace = Evaluator(PARAMS, DATES).evaluate(magi_household_income, facts)
    assert trace.outcome is Outcome.PASS
    assert trace.find("income_explained").value == [  # type: ignore[union-attr]
        "pat wages 1000.50: counted",
        "pat tanf 300: not MAGI income (435.603(e))",
        "pat cash_support_from_claimant 50: not counted (435.603(d)(3))",
    ]
    assert trace.find("annual_fpl").value == Decimal(15960)  # type: ignore[union-attr]
    assert trace.find("monthly_fpl").value == Decimal("1330.00")  # type: ignore[union-attr]
    assert trace.find("percent_fpl_after_disregard").value == Decimal("70.22")  # type: ignore[union-attr]
    zero = Evaluator(PARAMS, DATES).evaluate(
        magi_household_income,
        _facts(income=[{"person": "pat", "kind": "wages", "monthly_amount": 10}]),
    )
    assert zero.find("percent_fpl_after_disregard").value == Decimal(0)  # type: ignore[union-attr]
    renewal = EvaluationDates(benefit_month=date(2026, 3, 1))
    with pytest.raises(RuleError, match="this evaluation has no application_date"):
        Evaluator(PARAMS, renewal).evaluate(magi_household_income, facts)


def test_parameter_accessors_refuse_the_wrong_kind() -> None:
    limits = PARAMS.get("magi.household.child_age_limit", date(2026, 1, 1))
    assert limits.number("under") == Decimal(19)
    with pytest.raises(ParameterError, match="is keyed: name a key"):
        limits.number()
    with pytest.raises(ParameterError, match="has no key over"):
        limits.number("over")
    with pytest.raises(ParameterError, match="is not text"):
        limits.text("under")
    with pytest.raises(ParameterError, match="is not yes or no"):
        PARAMS.get("magi.income_disregard_pct_fpl", date(2026, 1, 1)).flag()
    with pytest.raises(ParameterError, match="is not a number"):
        PARAMS.get("magi.income.count_claimant_cash_support", date(2026, 1, 1)).number()
    with pytest.raises(ParameterError, match="has no key x"):
        PARAMS.get("magi.income_disregard_pct_fpl", date(2026, 1, 1)).number("x")


def _with(parameter_id: str, value: object) -> ParameterSet:
    values = [
        dataclasses.replace(v, value=value) if v.parameter_id == parameter_id else v
        for v in PARAMS.values()
    ]
    return ParameterSet(values, allow_drafts=True)


GRANDMA = {
    "applicant": "grandma",
    "people": [
        {
            "id": "grandma",
            "age": 72,
            "expects_to_file": False,
            "expects_to_be_claimed_by": "daughter",
        },
        {"id": "daughter", "age": 45, "expects_to_file": True},
    ],
    "relationships": [{"kind": "parent", "a": "grandma", "b": "daughter"}],
    "living_together": [["grandma", "daughter"]],
}


def test_cash_support_counts_only_under_the_state_election() -> None:
    facts = HouseholdIncomeFacts.model_validate(
        {
            "household": GRANDMA,
            "income": [
                {"person": "grandma", "kind": "social_security", "monthly_amount": 1000},
                {"person": "grandma", "kind": "cash_support_from_claimant", "monthly_amount": 500},
            ],
        }
    )
    elected = Evaluator(PARAMS, DATES).evaluate(magi_household_income, facts)
    assert elected.find("household_income").value == Decimal(1500)  # type: ignore[union-attr]
    params = _with("magi.income.count_claimant_cash_support", False)
    declined = Evaluator(params, DATES).evaluate(magi_household_income, facts)
    assert declined.find("household_income").value == Decimal(1000)  # type: ignore[union-attr]


def _parent_and_child(child: dict[str, object], *, parent_files: bool) -> dict[str, object]:
    return {
        "applicant": "mom",
        "people": [
            {"id": "mom", "age": 50, "expects_to_file": parent_files},
            {"id": "kid", **child},
        ],
        "relationships": [{"kind": "parent", "a": "mom", "b": "kid"}],
        "living_together": [["mom", "kid"]],
    }


def test_an_adult_claimed_by_a_parent_is_in_the_parents_household_for_d2i() -> None:
    adult = {"age": 22, "expects_to_file": False, "expects_to_be_claimed_by": "mom"}
    facts = HouseholdIncomeFacts.model_validate(
        {
            "household": _parent_and_child(adult, parent_files=True),
            "income": [
                {"person": "mom", "kind": "wages", "monthly_amount": 2000},
                {"person": "kid", "kind": "wages", "monthly_amount": 300},
            ],
            "tax_year": [{"person": "kid", "required_to_file": False}],
        }
    )
    trace = Evaluator(PARAMS, DATES).evaluate(magi_household_income, facts)
    assert trace.find("household_income").value == Decimal(2000)  # type: ignore[union-attr]


def test_a_child_of_non_filing_parents_uses_the_single_filer_table() -> None:
    # Nobody claims the child, so Publication 501 Table 1 applies, not the dependent table:
    # $2,000 of interest is below the $16,100 standard deduction, though above $1,350.
    child = {"age": 17, "expects_to_file": False}
    facts = HouseholdIncomeFacts.model_validate(
        {
            "household": _parent_and_child(child, parent_files=False),
            "income": [
                {"person": "mom", "kind": "wages", "monthly_amount": 2000},
                {"person": "kid", "kind": "interest", "monthly_amount": "166.67"},
            ],
            "tax_year": [
                {"person": "kid", "expected_annual_earned": 0, "expected_annual_unearned": 2000}
            ],
        }
    )
    trace = Evaluator(PARAMS, DATES).evaluate(magi_household_income, facts)
    assert trace.find("household_income").value == Decimal(2000)  # type: ignore[union-attr]


def test_an_unknown_pregnancy_counting_election_is_refused() -> None:
    params = _with("magi.household.pregnant_woman_in_others_household", "three")
    with pytest.raises(RuleError, match="unknown pregnancy counting three"):
        Evaluator(params, DATES).evaluate(magi_household, _facts().household)


@pytest.mark.parametrize(
    ("given", "message"),
    [
        ({}, "either monthly_amount, or amount and frequency"),
        ({"monthly_amount": 100, "amount": 100, "frequency": "weekly"}, "either monthly_amount"),
        ({"amount": 100}, "an amount needs its frequency"),
        ({"amount": 100, "frequency": "hourly"}, "hours_per_week goes with hourly pay"),
        ({"monthly_amount": 100, "hours_per_week": 40}, "hours_per_week goes with hourly pay"),
    ],
)
def test_income_is_said_one_way(given: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        IncomeItem(person="x", kind=IncomeKind.WAGES, **given)  # type: ignore[arg-type]


# 81 FR 4036: the 2016 table for the 48 contiguous states and DC, then $4,160 for each person
# over 8. 82 FR 8831: $12,060 for one and $4,180 for each other person in 2017.
@pytest.mark.parametrize(
    ("applied", "size", "annual"),
    [
        (date(2016, 6, 1), 1, 11880),
        (date(2016, 6, 1), 2, 16020),
        (date(2016, 6, 1), 6, 32580),
        (date(2016, 6, 1), 7, 36730),
        (date(2016, 6, 1), 8, 40890),
        (date(2016, 6, 1), 10, 40890 + 2 * 4160),
        (date(2016, 1, 25), 3, 20160),
        (date(2017, 1, 25), 3, 20160),
        (date(2017, 1, 26), 3, 12060 + 2 * 4180),
        (date(2016, 1, 24), 3, 11770 + 2 * 4160),
    ],
)
def test_2016_takes_the_published_table_by_size(applied: date, size: int, annual: int) -> None:
    dates = EvaluationDates(benefit_month=applied.replace(day=1), application_date=applied)
    found = Evaluator(PARAMS, dates).evaluate(poverty_guideline, FamilySize(family_size=size))
    assert found.find("annual_fpl").value == annual  # type: ignore[union-attr]
    used = {p.parameter_id for p in parameters_used(found)}
    table = date(2016, 1, 25) <= applied < date(2017, 1, 26)
    assert ("federal.fpl.by_size_annual" in used) is table
    assert ("federal.fpl.additional_person_annual" in used) is not table


def test_an_unknown_parameter_is_still_an_error_when_it_may_have_no_value() -> None:
    with pytest.raises(ParameterError, match="unknown parameter"):
        PARAMS.holds("federal.fpl.no_such_figure", date(2016, 6, 1))
