"""SNAP income, deductions and tests (#33). Worked cases are in api/golden/snap/income.yaml."""

import dataclasses
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.golden import repository_parameters
from app.params import ParameterSet
from app.rules import EvaluationDates, Evaluator, Outcome
from app.rules.programs.snap.financial import (
    SnapFinancialFacts,
    by_size,
    dollars,
    snap_income_and_resource_tests,
    snap_net_income,
)

PARAMS = repository_parameters()
DATES = EvaluationDates(benefit_month=date(2026, 11, 1))
ONE = {"applicant": "pat", "people": [{"id": "pat", "age": 40}]}


def _facts(**kw: Any) -> SnapFinancialFacts:
    return SnapFinancialFacts.model_validate({"household": ONE, **kw})


def _net(facts: SnapFinancialFacts, params: ParameterSet = PARAMS):  # type: ignore[no-untyped-def]
    return Evaluator(params, DATES).evaluate(snap_net_income, facts)


def _tests(facts: SnapFinancialFacts):  # type: ignore[no-untyped-def]
    return Evaluator(PARAMS, DATES).evaluate(snap_income_and_resource_tests, facts)


def _value(trace: Any, name: str) -> Any:
    found = trace.find(name)
    assert found is not None, name
    return found.value


def test_rounding_is_half_up_to_whole_dollars() -> None:
    assert dollars(Decimal("10.49")) == 10
    assert dollars(Decimal("10.50")) == 11


def test_tables_extend_past_the_largest_size_listed() -> None:
    on = date(2026, 11, 1)
    assert by_size(PARAMS.get("snap.income_limit.net_100", on), 8) == 4644
    assert by_size(PARAMS.get("snap.income_limit.net_100", on), 10) == 4644 + 2 * 474
    assert by_size(PARAMS.get("snap.income_limit.bbce_185", on), 17) == 15607 + 877
    assert by_size(PARAMS.get("snap.deduction.standard", on), 9) == 308


def test_an_undecided_household_leaves_income_and_tests_undecided() -> None:
    facts = SnapFinancialFacts.model_validate(
        {
            "household": {
                "applicant": "mom",
                "people": [{"id": "mom", "age": 40}, {"id": "kid"}],
                "relationships": [{"kind": "parent", "a": "mom", "b": "kid"}],
                "living_together": [["mom", "kid"]],
            },
        }
    )
    assert _net(facts).outcome is Outcome.UNKNOWN
    trace = _tests(facts)
    assert trace.outcome is Outcome.UNKNOWN
    assert trace.find("gross_income") is None


def test_a_household_nobody_can_take_part_in_is_denied_for_that_reason() -> None:
    nobody = {"applicant": "pat", "people": [{"id": "pat", "age": 40, "ineligibility": "student"}]}
    facts = _facts(household=nobody, countable_resources=0)
    for trace in (_net(facts), _tests(facts)):  # no budget, and no limit for a size of zero
        assert trace.outcome is Outcome.FAIL
        assert trace.reason_codes() == ["SNAP-HH-NO-ELIGIBLE-MEMBER"]
        assert trace.find("gross_income") is None


def _mixed_status(income: str, *ineligible: str, **roles: str) -> Any:
    """A household of ``dad``, who earns ``income`` and is a noncitizen, and the others."""
    people = [{"id": "dad", "age": 40, "ineligibility": "noncitizen"}]
    people += [{"id": p, "age": 38, "ineligibility": "no_ssn"} for p in ineligible]
    people += [{"id": p, "age": 30} | ({"ineligibility": r} if r else {}) for p, r in roles.items()]
    ids = [p["id"] for p in people]
    return _net(
        SnapFinancialFacts.model_validate(
            {
                "household": {
                    "applicant": ids[-1],
                    "people": people,
                    "living_together": [ids],
                    "purchase_and_prepare_together": [ids],
                },
                "income": [{"person": "dad", "kind": "unemployment", "monthly_amount": income}],
            }
        )
    )


def test_the_shares_of_all_prorated_members_are_left_out() -> None:
    """Worked examples published by Wisconsin (FoodShare Handbook 4.7.5, example 2: $128 of one
    ineligible immigrant, five people, two of them ineligible, counts $76.80) and Santa Clara
    County ($500, four people, two ineligible, counts $250)."""
    assert _value(_mixed_status("128", "mom", a="", b="", c=""), "gross_income") == 77
    assert _value(_mixed_status("500", "mom", a="", b=""), "gross_income") == 250
    # One ineligible member, as before; a student is not in the household and has no share.
    assert _value(_mixed_status("500", a="", b="", c=""), "gross_income") == 375
    assert _value(_mixed_status("300", a="student", b="", c=""), "gross_income") == 200
    # A member whose income counts in full keeps a counted share.
    work = _mixed_status("300", a="work_requirement", b="")
    assert _value(work, "gross_income") == 200


@pytest.mark.parametrize(
    ("others", "gross"),
    [
        ([], 554),
        ([("dad", "in_kind", 50)], 554),  # excluded, so not an income
        ([("dad", "unemployment", 0)], 554),
        ([("dad", "unemployment", 300)], 569),  # two thirds of 854
        ([("dad", "wages", 300)], 569),
        ([("mom", "unemployment", 300)], 854),  # hers counts in full and does not divide his
    ],
)
def test_a_grant_paid_to_a_prorated_member_is_divided_only_with_income_of_their_own(
    others: list[tuple[str, str, int]], gross: int
) -> None:
    """218-RICR-20-00-1 section 1.5.6(A)(1)(a)(2)(BB)."""
    income = [("dad", "tanf", 554), *others]
    trace = _net(
        SnapFinancialFacts.model_validate(
            {
                "household": {
                    "applicant": "mom",
                    "people": [
                        {"id": "mom", "age": 38},
                        {"id": "dad", "age": 40, "ineligibility": "noncitizen"},
                        {"id": "kid", "age": 9},
                    ],
                    "living_together": [["mom", "dad", "kid"]],
                    "purchase_and_prepare_together": [["mom", "dad", "kid"]],
                },
                "income": [{"person": p, "kind": k, "monthly_amount": a} for p, k, a in income],
            }
        )
    )
    assert _value(trace, "gross_income") == gross


def test_each_prorated_member_is_looked_at_alone() -> None:
    """The mother's wages are hers, so the grant the father receives still counts in full."""
    household = {
        "applicant": "kid",
        "people": [
            {"id": "mom", "age": 38, "ineligibility": "noncitizen"},
            {"id": "dad", "age": 40, "ineligibility": "noncitizen"},
            {"id": "kid", "age": 9},
        ],
        "living_together": [["mom", "dad", "kid"]],
        "purchase_and_prepare_together": [["mom", "dad", "kid"]],
    }
    income = [
        {"person": "dad", "kind": "tanf", "monthly_amount": 554},
        {"person": "mom", "kind": "wages", "monthly_amount": 300},
    ]
    facts = SnapFinancialFacts.model_validate({"household": household, "income": income})
    assert _value(_net(facts), "gross_income") == 554 + 100


def _with_gran(ineligibility: str | None, **facts: Any) -> SnapFinancialFacts:
    """``mom``, who is 40, and her mother, who is 70."""
    household = {
        "applicant": "mom",
        "people": [
            {"id": "mom", "age": 40},
            {"id": "gran", "age": 70, "ineligibility": ineligibility},
        ],
        "living_together": [["mom", "gran"]],
        "purchase_and_prepare_together": [["mom", "gran"]],
    }
    return SnapFinancialFacts.model_validate({"household": household, **facts})


@pytest.mark.parametrize(
    ("ineligibility", "keeps"),
    [
        (None, True),
        ("intentional_program_violation", True),
        ("work_requirement", True),
        ("fleeing_felon", True),
        ("noncitizen", False),
        ("no_ssn", False),
        ("student", False),
    ],
)
def test_the_deductions_of_an_elderly_member_stay_while_they_are_disqualified(
    ineligibility: str | None, keeps: bool
) -> None:
    """7 CFR 273.11(c)(1)(i); 218-RICR-20-00-1 section 1.5.6(A)(1)(b)(1)(AA)."""
    bills = {"rent_or_mortgage": 1200, "medical": 400, "energy_assistance_received": True}
    income = [{"person": "mom", "kind": "unemployment", "monthly_amount": 1000}]
    trace = _net(_with_gran(ineligibility, income=income, expenses=bills))
    names = ("medical_deduction", "shelter_costs", "excess_shelter_deduction", "net_income")
    assert [_value(trace, name) for name in names] == (
        # 400 - 35 = 365; 1,000 - 217 - 365 = 418; with the allowance, 2,074 - 209, uncapped
        [365, 2074, 1865, 0]
        # 1,000 - 217 = 783; 1,200 - 391.50 is over the cap
        if keeps
        else [0, 1200, 769, 14]
    )
    # The limits go by those who can take part, so what she brings there ends.
    assert _value(trace, "elderly_or_disabled_household") is (ineligibility is None)


def test_a_disqualified_elderly_member_does_not_lift_the_limits() -> None:
    income = [{"person": "mom", "kind": "unemployment", "monthly_amount": 1730}]
    facts = {"income": income, "countable_resources": 3001}
    trace = _tests(_with_gran("intentional_program_violation", **facts))
    assert trace.reason_codes() == ["SNAP-GROSS-OVER", "SNAP-RESOURCES-OVER", "SNAP-NET-OVER"]
    assert _tests(_with_gran(None, **facts)).outcome is Outcome.PASS


def test_unknown_resources_leave_the_tests_undecided() -> None:
    trace = _tests(_facts(income=[{"person": "pat", "kind": "wages", "monthly_amount": 100}]))
    assert trace.outcome is Outcome.UNKNOWN


def test_over_the_categorical_ceiling_the_normal_tests_apply() -> None:
    trace = _tests(
        _facts(
            income=[{"person": "pat", "kind": "wages", "monthly_amount": 2462}],
            categorical="tanf_service",
            countable_resources=0,
        )
    )
    assert trace.outcome is Outcome.FAIL
    # Net income is 2,462 - 492 - 217 = 1,753, over $1,330 too.
    assert sorted(trace.reason_codes()) == ["SNAP-GROSS-OVER", "SNAP-NET-OVER"]
    outcomes = {c.label: c.outcome for c in trace.walk()}
    assert outcomes["Gross income within the categorical eligibility limit"] is Outcome.FAIL
    assert outcomes["Gross income at or below 130% of poverty"] is Outcome.FAIL


def test_utilities_without_the_standard_allowance() -> None:
    phone = _net(
        _facts(
            income=[{"person": "pat", "kind": "unemployment", "monthly_amount": 600}],
            expenses={"rent_or_mortgage": 300, "other_utilities": "40.40", "telephone": True},
        )
    )
    assert _value(phone, "shelter_costs") == 368  # 300 + 40.40 + 28
    # A household without an elderly or disabled member needs heating or cooling bills.
    liheap = _net(_facts(expenses={"rent_or_mortgage": 300, "energy_assistance_received": True}))
    assert _value(liheap, "shelter_costs") == 300
    homeless = _net(_facts(expenses={"homeless": True}))
    assert _value(homeless, "shelter_costs") == 0  # no shelter costs, no estimate


def test_disability_and_medical_costs() -> None:
    disabled = _net(_facts(disabled=["pat"], expenses={"medical": 35}))
    assert _value(disabled, "elderly_or_disabled_household") is True
    assert _value(disabled, "medical_deduction") == 0  # not over $35
    over = _net(_facts(disabled=["pat"], expenses={"medical": "35.01"}))
    assert _value(over, "medical_deduction") == 183
    not_ed = _net(_facts(expenses={"medical": 500}))
    assert _value(not_ed, "medical_deduction") == 0


def test_disqualified_members_count_fully_and_students_not_at_all() -> None:
    household = {
        "applicant": "mom",
        "people": [
            {"id": "mom", "age": 40},
            {"id": "dad", "age": 41, "ineligibility": "intentional_program_violation"},
            {"id": "kid", "age": 20, "ineligibility": "student"},
        ],
        "relationships": [
            {"kind": "spouse", "a": "mom", "b": "dad"},
            {"kind": "parent", "a": "mom", "b": "kid"},
        ],
        "living_together": [["mom", "dad", "kid"]],
    }
    trace = _net(
        SnapFinancialFacts.model_validate(
            {
                "household": household,
                "income": [
                    {"person": "dad", "kind": "wages", "monthly_amount": 700},
                    {"person": "kid", "kind": "wages", "monthly_amount": 900},
                    {"person": "mom", "kind": "in_kind", "monthly_amount": 50},
                ],
            }
        )
    )
    assert _value(trace, "gross_income") == 700
    assert trace.find("income[1]") is None


def test_child_support_as_a_deduction_is_not_excluded_from_gross() -> None:
    values = [
        dataclasses.replace(v, value="deduction")
        if v.parameter_id == "snap.child_support_paid"
        else v
        for v in PARAMS.values()
    ]
    facts = _facts(
        income=[{"person": "pat", "kind": "wages", "monthly_amount": 1500}],
        expenses={"child_support_paid": 300},
    )
    trace = _net(facts, ParameterSet(values, allow_drafts=True))
    assert _value(trace, "gross_income") == 1500


def test_net_income_never_goes_below_zero() -> None:
    trace = _net(_facts(expenses={"dependent_care": 50, "rent_or_mortgage": 2000}))
    assert _value(trace, "net_income") == 0
    assert _value(trace, "excess_shelter_deduction") == 769


@pytest.mark.parametrize("amount", ["1729", "1730"])
def test_gross_limit_is_inclusive(amount: str) -> None:
    trace = _tests(
        _facts(
            income=[{"person": "pat", "kind": "wages", "monthly_amount": amount}],
            expenses={"rent_or_mortgage": 1000},
            countable_resources=0,
        )
    )
    assert trace.outcome is (Outcome.PASS if amount == "1729" else Outcome.FAIL)


amounts = st.decimals(min_value=0, max_value=6000, places=2)
RANK = {Outcome.PASS: 0, Outcome.UNKNOWN: 1, Outcome.FAIL: 2}


@settings(max_examples=60, deadline=None)
@given(
    wages=amounts,
    extra=st.decimals(min_value=0, max_value=1000, places=2),
    rent=amounts,
    elderly=st.booleans(),
    categorical=st.sampled_from(["none", "tanf_service"]),
)
def test_more_income_never_lowers_net_income_or_helps_eligibility(
    wages: Decimal, extra: Decimal, rent: Decimal, elderly: bool, categorical: str
) -> None:
    def run(pay: Decimal):  # type: ignore[no-untyped-def]
        return _tests(
            SnapFinancialFacts.model_validate(
                {
                    "household": {
                        "applicant": "pat",
                        "people": [{"id": "pat", "age": 70 if elderly else 40}],
                    },
                    "income": [{"person": "pat", "kind": "wages", "monthly_amount": pay}],
                    "expenses": {"rent_or_mortgage": rent, "heating_or_cooling_billed": True},
                    "countable_resources": 0,
                    "categorical": categorical,
                }
            )
        )

    low, high = run(wages), run(wages + extra)
    assert _value(high, "gross_income") >= _value(low, "gross_income")
    assert _value(high, "net_income") >= _value(low, "net_income")
    assert RANK[high.outcome] >= RANK[low.outcome]


@settings(max_examples=40, deadline=None)
@given(rent=amounts, more=st.decimals(min_value=0, max_value=1000, places=2), wages=amounts)
def test_more_shelter_cost_never_raises_net_income(
    rent: Decimal, more: Decimal, wages: Decimal
) -> None:
    def net(r: Decimal) -> Any:
        trace = _net(
            _facts(
                income=[{"person": "pat", "kind": "wages", "monthly_amount": wages}],
                expenses={"rent_or_mortgage": r},
            )
        )
        return _value(trace, "net_income")

    assert net(rent + more) <= net(rent)


def test_age_sixty_is_elderly_but_not_when_the_member_is_ineligible() -> None:
    sixty = _net(
        SnapFinancialFacts.model_validate(
            {"household": {"applicant": "pat", "people": [{"id": "pat", "age": 60}]}}
        )
    )
    assert _value(sixty, "elderly_or_disabled_household") is True
    fifty_nine = _net(
        SnapFinancialFacts.model_validate(
            {"household": {"applicant": "pat", "people": [{"id": "pat", "age": 59}]}}
        )
    )
    assert _value(fifty_nine, "elderly_or_disabled_household") is False
    household = {
        "applicant": "mom",
        "people": [{"id": "mom", "age": 40}, {"id": "gran", "age": 80, "ineligibility": "no_ssn"}],
        "living_together": [["mom", "gran"]],
        "purchase_and_prepare_together": [["mom", "gran"]],
    }
    mixed = _net(SnapFinancialFacts.model_validate({"household": household}))
    assert _value(mixed, "elderly_or_disabled_household") is False


def test_excluded_income_is_not_counted() -> None:
    trace = _net(
        _facts(
            income=[
                {"person": "pat", "kind": "lump_sum", "monthly_amount": 5000},
                {"person": "pat", "kind": "unemployment", "monthly_amount": 400},
            ]
        )
    )
    assert _value(trace, "gross_income") == 400


def test_dependent_care_is_deducted() -> None:
    trace = _net(
        _facts(
            income=[{"person": "pat", "kind": "unemployment", "monthly_amount": 1000}],
            expenses={"dependent_care": "150.50"},
        )
    )
    assert _value(trace, "dependent_care_deduction") == 151
    assert _value(trace, "net_income") == 1000 - 217 - 151


def test_a_homeless_household_may_claim_higher_actual_costs() -> None:
    trace = _net(
        _facts(expenses={"homeless": True, "homeless_shelter_costs": True, "rent_or_mortgage": 400})
    )
    assert _value(trace, "shelter_costs") == 400


@pytest.mark.parametrize(("unemployment", "outcome"), [(1547, Outcome.PASS), (1548, Outcome.FAIL)])
def test_net_limit_is_inclusive(unemployment: int, outcome: Outcome) -> None:
    trace = _tests(
        _facts(
            income=[{"person": "pat", "kind": "unemployment", "monthly_amount": unemployment}],
            countable_resources=0,
        )
    )
    assert _value(trace, "net_income") == unemployment - 217  # the limit for one is $1,330
    assert trace.outcome is outcome


@pytest.mark.parametrize(
    ("size", "outcome"), [(1, Outcome.PASS), (2, Outcome.PASS), (3, Outcome.FAIL)]
)
def test_one_and_two_person_service_households_skip_the_net_test(
    size: int, outcome: Outcome
) -> None:
    """RICR 1.15(A)(6)(a). Gross is within 185% and net is over 100% for every size."""
    people = [{"id": f"p{n}", "age": 40} for n in range(size)]
    home = [[p["id"] for p in people]]
    trace = _tests(
        SnapFinancialFacts.model_validate(
            {
                "household": {
                    "applicant": "p0",
                    "people": people,
                    "living_together": home,
                    "purchase_and_prepare_together": home,
                },
                "income": [
                    {
                        "person": "p0",
                        "kind": "unemployment",
                        "monthly_amount": {1: 2461, 2: 3337, 3: 4212}[size],
                    }
                ],
                "categorical": "tanf_service",
            }
        )
    )
    assert trace.outcome is outcome
    assert trace.reason_codes() == ([] if size < 3 else ["SNAP-NET-OVER"])


def test_each_income_entry_is_rounded_before_adding() -> None:
    trace = _net(
        _facts(
            income=[
                {"person": "pat", "kind": "wages", "monthly_amount": "100.49"},
                {"person": "pat", "kind": "tips", "monthly_amount": "100.49"},
            ]
        )
    )
    assert _value(trace, "gross_income") == 200  # not 200.98, rounded to 201
