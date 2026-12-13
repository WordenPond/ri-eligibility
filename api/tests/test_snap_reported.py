"""Reported income, bills, resources and disability as SNAP counts them (#113). Worked cases are
in api/golden/snap/: monthly_income, monthly_expense, expenses, resources and disability."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.golden import repository_parameters
from app.models.financial import ExpenseType, Frequency, IncomeType, ResourceType
from app.models.status import DisabilitySource
from app.rules import (
    Criterion,
    EvaluationDates,
    Evaluator,
    Outcome,
    facts_needed,
    facts_to_verify,
)
from app.rules.programs.snap.reported import (
    INCOME_KINDS,
    DisabilityBenefit,
    SnapDisabilityFacts,
    SnapExpenseFacts,
    SnapExpensesFacts,
    SnapIncomeFacts,
    SnapResourceFacts,
    snap_countable_resources,
    snap_disability,
    snap_expenses,
    snap_monthly_expense,
    snap_monthly_income,
)

PARAMS = repository_parameters()
NOVEMBER = date(2026, 11, 1)
EVALUATOR = Evaluator(PARAMS, EvaluationDates(benefit_month=NOVEMBER))
P, U, W, F = Outcome.PASS, Outcome.UNKNOWN, Outcome.PENDING_VERIFICATION, Outcome.FAIL
FACT = uuid.UUID(int=7)
amounts = st.decimals(min_value=0, max_value=20_000, places=2)


def _income(**item: Any) -> Criterion:
    about = {
        k: item.pop(k)
        for k in ("age", "under_parental_control", "in_school_half_time")
        if k in item
    }
    given_item = {"person": "ana", "type": "wages", "amount": 100, "frequency": "monthly"}
    facts = SnapIncomeFacts.model_validate({"item": given_item | item, **about})
    return EVALUATOR.evaluate(snap_monthly_income, facts)


def _expense(item: dict[str, Any], **about: Any) -> Criterion:
    given_item = {"type": "rent", "amount": 100, "frequency": "monthly", "paid_by": "ana"}
    facts = SnapExpenseFacts.model_validate({"item": given_item | item, **about})
    return EVALUATOR.evaluate(snap_monthly_expense, facts)


def _expenses(*items: dict[str, Any], **about: Any) -> Criterion:
    given_item = {"type": "rent", "amount": 100, "frequency": "monthly", "paid_by": "ana"}
    facts = SnapExpensesFacts.model_validate(
        {"items": [given_item | i for i in items], "roles": {"ana": "member"}, **about}
    )
    return EVALUATOR.evaluate(snap_expenses, facts)


def _resources(*items: dict[str, Any], **about: Any) -> Criterion:
    given_item = {"type": "savings", "owners": [{"person": "ana"}], "verification": "verified"}
    facts = SnapResourceFacts.model_validate(
        {
            "items": [given_item | i for i in items],
            "roles": {"ana": "member"},
            "ages": {"ana": 36},
            **about,
        }
    )
    return EVALUATOR.evaluate(snap_countable_resources, facts)


def _disability(**about: Any) -> Criterion:
    facts = SnapDisabilityFacts.model_validate({"person": "ana", **about})
    return EVALUATOR.evaluate(snap_disability, facts)


def _value(trace: Criterion, name: str) -> Any:
    found = trace.find(name)
    assert found is not None, name
    return found.value


def _needed(trace: Criterion) -> list[tuple[str, str | None]]:
    return [(f.fact, f.person) for f in facts_needed(trace)]


def _to_verify(trace: Criterion) -> list[tuple[str, str | None]]:
    return [(f.fact, f.person) for f in facts_to_verify(trace)]


# -- income ------------------------------------------------------------------------------


def test_every_kind_of_income_and_frequency_has_a_treatment() -> None:
    assert set(INCOME_KINDS) == set(IncomeType)
    for kind in IncomeType:
        for frequency in Frequency:
            trace = _income(
                type=kind,
                frequency=frequency,
                hours_per_week=10,
                business_expenses=0,
                verification="verified",
            )
            excluded = kind in (IncomeType.LUMP_SUM, IncomeType.IN_KIND, IncomeType.CAPITAL_GAINS)
            rare = frequency not in (
                Frequency.HOURLY,
                Frequency.WEEKLY,
                Frequency.BIWEEKLY,
                Frequency.SEMIMONTHLY,
                Frequency.MONTHLY,
            )
            averaged = kind is IncomeType.SELF_EMPLOYMENT and frequency is Frequency.ANNUALLY
            assert trace.outcome is (U if rare and not excluded and not averaged else P), (
                kind,
                frequency,
            )
            if trace.outcome is U:
                assert _needed(trace) == [("monthly_amount", "ana")]


def test_an_open_income_says_which_record_it_is_about() -> None:
    trace = _income(frequency="quarterly", fact_id=FACT)
    assert [f.to_dict() for f in facts_needed(trace)] == [
        {"fact": "monthly_amount", "person": "ana", "fact_id": str(FACT)}
    ]
    # It still has to be verified too, once there is an amount.
    assert _to_verify(trace) == [("income", "ana")]


@pytest.mark.parametrize(
    ("item", "outcome"),
    [
        ({"verification": "unverified"}, W),
        ({"verification": "pending"}, W),
        ({"verification": "discrepant"}, W),
        ({"verification": "verified"}, P),
        ({"verification": "reasonably_compatible"}, P),
        ({"verification": "not_required"}, P),
        ({"verification": "unverified", "amount": 0}, P),  # nothing to prove
        ({"verification": "unverified", "type": "in_kind"}, P),  # it does not count
        ({"verification": "discrepant", "type": "in_kind"}, W),  # but it is questionable
    ],
)
def test_counted_income_has_to_be_verified(item: dict[str, Any], outcome: Outcome) -> None:
    trace = _income(**item)
    assert trace.outcome is outcome
    assert _to_verify(trace) == ([("income", "ana")] if outcome is W else [])


def test_the_costs_of_a_business_come_off_each_payment_before_it_is_converted() -> None:
    trace = _income(
        type="self_employment",
        amount=400,
        business_expenses=150,
        frequency="weekly",
        verification="verified",
    )
    assert _value(trace, "monthly_income") == 1083  # 250 x 4.3333 = 1,083.33
    rental = _income(type="rental", amount=900, business_expenses=250, verification="verified")
    assert _value(rental, "monthly_income") == 650


def test_wages_have_no_business_expenses_to_ask_about() -> None:
    assert _needed(_income(frequency="annually")) == [("monthly_amount", "ana")]


@pytest.mark.parametrize(
    ("about", "counted"),
    [
        ({"age": 17, "in_school_half_time": True}, False),
        ({"age": 18, "in_school_half_time": True}, True),
        ({"age": 17, "in_school_half_time": False}, True),
        ({"age": 18}, True),  # at 18 nobody has to say whether they are in school
        ({"in_school_half_time": False}, True),  # nor how old someone out of school is
    ],
)
def test_the_earnings_of_a_child_in_school(about: dict[str, Any], counted: bool) -> None:
    trace = _income(under_parental_control=True, verification="verified", **about)
    assert trace.outcome is P
    assert _value(trace, "monthly_income") == (100 if counted else 0)
    # Without an adult who has parental control, or for any other kind of income, it counts.
    alone = _income(under_parental_control=False, verification="verified", **about)
    assert _value(alone, "monthly_income") == 100
    benefit = _income(
        under_parental_control=True, verification="verified", type="social_security", **about
    )
    assert _value(benefit, "monthly_income") == 100


@pytest.mark.parametrize(
    ("about", "needed"),
    [
        ({}, [("age", "ana"), ("in_school_half_time", "ana")]),
        ({"age": 16}, [("in_school_half_time", "ana")]),
        ({"in_school_half_time": True}, [("age", "ana")]),
    ],
)
def test_what_decides_whether_a_childs_earnings_count_is_asked(
    about: dict[str, Any], needed: list[tuple[str, str]]
) -> None:
    trace = _income(under_parental_control=True, **about)
    assert (trace.outcome, _needed(trace)) == (U, needed)
    assert _value(trace, "monthly_income") is None
    assert _to_verify(trace) == [("income", "ana")]  # in case they count


@given(st.sampled_from(IncomeType), amounts, amounts, st.sampled_from(Frequency), amounts)
def test_monthly_income_is_whole_dollars_and_never_falls_when_pay_rises(
    kind: IncomeType, low: Decimal, more: Decimal, frequency: Frequency, costs: Decimal
) -> None:
    common = {"type": kind, "frequency": frequency, "hours_per_week": 20}
    common |= {"business_expenses": costs, "verification": "verified"}
    before = _value(_income(amount=low, **common), "monthly_income")
    after = _value(_income(amount=low + more, **common), "monthly_income")
    assert (before is None) == (after is None)  # the amount never decides what is asked
    if before is not None:
        assert 0 <= before <= after
        assert before == before.to_integral_value()


# -- expenses ----------------------------------------------------------------------------


def test_every_kind_of_expense_has_a_treatment() -> None:
    deducted = {
        t
        for t in ExpenseType
        if _value(
            _expense({"type": t, "verification": "verified"}, for_elderly_or_disabled=True),
            "monthly_expense",
        )
        == 100
    }
    assert set(ExpenseType) - deducted == {
        ExpenseType.OTHER_UTILITY,
        ExpenseType.ALIMONY_PAID,
        ExpenseType.STUDENT_LOAN_INTEREST,
        ExpenseType.OTHER,
    }


@pytest.mark.parametrize(
    ("kind", "outcome"),
    [
        ("rent", P),
        ("dependent_care", P),
        ("electric", P),
        ("telephone", P),
        ("child_support_paid", W),
        ("medical", W),
        ("health_insurance_premium", W),
        ("heating_cooling", W),
        ("alimony_paid", P),
    ],
)
def test_which_expenses_have_to_be_verified(kind: str, outcome: Outcome) -> None:
    trace = _expense({"type": kind}, for_elderly_or_disabled=True)
    assert trace.outcome is outcome
    assert _to_verify(trace) == ([("expense", "ana")] if outcome is W else [])
    assert _expense({"type": kind, "amount": 0}, for_elderly_or_disabled=True).outcome is P
    # Anything that contradicts another source is questionable (RICR 1.6.2(A)(1)).
    questionable = _expense(
        {"type": kind, "verification": "discrepant"}, for_elderly_or_disabled=True
    )
    assert questionable.outcome is W


@pytest.mark.parametrize(
    ("frequency", "monthly"),
    [("quarterly", "33.33"), ("semiannually", "16.67"), ("annually", "8.33")],
)
def test_a_bill_averaged_over_the_months_it_covers(frequency: str, monthly: str) -> None:
    trace = _expense({"frequency": frequency}, average_expenses=True)
    assert (trace.outcome, _value(trace, "monthly_expense")) == (P, Decimal(monthly))
    asked = _expense({"frequency": frequency})
    assert (asked.outcome, _needed(asked)) == (U, [("average_expenses", "ana")])
    declined = _expense({"frequency": frequency}, average_expenses=False)
    assert (declined.outcome, _needed(declined)) == (U, [("monthly_amount", "ana")])


def test_a_bill_paid_once_has_no_months_to_average_over() -> None:
    for choice in (None, True, False):
        trace = _expense({"frequency": "one_time"}, average_expenses=choice)
        assert (trace.outcome, _needed(trace)) == (U, [("monthly_amount", "ana")])


@pytest.mark.parametrize(
    ("kind", "share"),
    [
        ("rent", "60.00"),
        ("dependent_care", "60.00"),
        ("child_support_paid", "60.00"),
        ("medical", "100.00"),  # 273.11(c)(2)(iii) divides the other three only
        ("electric", "100.00"),
    ],
)
def test_the_shares_of_ineligible_payers_are_left_out(kind: str, share: str) -> None:
    item = {"type": kind, "verification": "verified"}
    about = {"people": 5, "shares_counted": 3, "for_elderly_or_disabled": True}
    left_out = _expense(item, payer_share_left_out=True, **about)
    assert _value(left_out, "monthly_expense") == Decimal(share)
    assert _value(_expense(item, **about), "monthly_expense") == 100


@given(amounts, amounts, st.integers(1, 8), st.data())
def test_a_divided_bill_never_exceeds_the_bill_and_grows_with_it(
    amount: Decimal, more: Decimal, people: int, data: st.DataObject
) -> None:
    shares = data.draw(st.integers(0, people))
    about = {"people": people, "shares_counted": shares, "payer_share_left_out": True}
    before = _value(_expense({"amount": amount}, **about), "monthly_expense")
    after = _value(_expense({"amount": amount + more}, **about), "monthly_expense")
    assert 0 <= before <= amount
    assert before <= after


def test_bills_are_added_up_by_kind() -> None:
    trace = _expenses(
        {"type": "rent", "amount": 800},
        {"type": "property_tax", "amount": 50},
        {"type": "electric", "amount": 60},
        {"type": "water_sewer", "amount": 15},
        {"type": "dependent_care", "amount": 200},
        {"type": "child_support_paid", "amount": 120, "verification": "verified"},
        {"type": "telephone", "amount": 40},
        {"type": "alimony_paid", "amount": 500},
    )
    assert trace.outcome is P
    assert _value(trace, "deductible_expenses") == {
        "rent_or_mortgage": 850,
        "other_utilities": 75,
        "dependent_care": 200,
        "child_support_paid": 120,
        "medical": 0,
        "heating_or_cooling_billed": False,
        "telephone": True,
        "energy_assistance_received": False,
        "homeless": False,
        "homeless_shelter_costs": False,
    }


def test_a_bill_of_nothing_brings_no_allowance() -> None:
    trace = _expenses(
        {"type": "heating_cooling", "amount": 0},
        {"type": "heating_cooling", "amount": 90, "verification": "verified"},
        {"type": "telephone", "amount": 0},
    )
    totals = _value(trace, "deductible_expenses")
    assert (totals["heating_or_cooling_billed"], totals["telephone"]) == (True, False)
    none = _expenses({"type": "heating_cooling", "amount": 0})
    assert _value(none, "deductible_expenses")["heating_or_cooling_billed"] is False
    # One bill is enough, whichever comes first.
    later_nothing = _expenses(
        {"type": "telephone", "amount": 40}, {"type": "telephone", "amount": 0}
    )
    assert _value(later_nothing, "deductible_expenses")["telephone"] is True


def test_only_a_bill_an_ineligible_member_pays_is_divided() -> None:
    roles = {"ana": "member", "omar": "excluded_prorate"}
    for payer, rent in (("ana", 600), ("omar", 300)):
        trace = _expenses(
            {"amount": 600, "paid_by": payer}, roles=roles, with_own_income=["ana", "omar"]
        )
        assert _value(trace, "deductible_expenses")["rent_or_mortgage"] == rent


def test_a_bill_still_open_is_left_out_of_the_totals_until_it_is_answered() -> None:
    trace = _expenses(
        {"amount": 1200, "frequency": "annually"},
        {"type": "heating_cooling", "frequency": "annually", "verification": "verified"},
        {"amount": 700},
    )
    assert (trace.outcome, _needed(trace)) == (U, [("average_expenses", "ana")])
    totals = _value(trace, "deductible_expenses")
    assert (totals["rent_or_mortgage"], totals["heating_or_cooling_billed"]) == (700, False)


@pytest.mark.parametrize(
    ("bill", "about", "outcome", "medical"),
    [
        # Alone, or where everyone is elderly or disabled, it can only be theirs.
        ({}, {"elderly_or_disabled": ["ana"]}, P, 100),
        ({}, {}, P, 0),
        ({}, {"roles": {"ana": "member", "ben": "member"}, "elderly_or_disabled": ["ben"]}, U, 0),
        (
            {"for_person": "ben"},
            {"roles": {"ana": "member", "ben": "member"}, "elderly_or_disabled": ["ben"]},
            P,
            100,
        ),
        (
            {"for_person": "ana"},
            {"roles": {"ana": "member", "ben": "member"}, "elderly_or_disabled": ["ben"]},
            P,
            0,
        ),
        # 273.11(c)(1): a disqualified member's costs still count. (c)(2): these do not.
        (
            {"for_person": "ben"},
            {"roles": {"ana": "member", "ben": "excluded_full"}, "elderly_or_disabled": ["ben"]},
            P,
            100,
        ),
        (
            {"for_person": "ben"},
            {"roles": {"ana": "member", "ben": "excluded_prorate"}, "elderly_or_disabled": ["ben"]},
            P,
            0,
        ),
        (
            {},
            {"roles": {"ana": "member", "ben": "excluded_prorate"}, "elderly_or_disabled": ["ben"]},
            P,
            0,
        ),
    ],
)
def test_whose_medical_costs_count(
    bill: dict[str, Any], about: dict[str, Any], outcome: Outcome, medical: int
) -> None:
    received = {"energy_assistance": {"received": False, "verification": "verified"}}
    trace = _expenses({"type": "medical", "verification": "verified"} | bill, **received, **about)
    assert trace.outcome is outcome
    assert _value(trace, "deductible_expenses")["medical"] == medical
    if outcome is U:
        assert _needed(trace) == [("medical_expense_is_for", "ana")]


@pytest.mark.parametrize(
    ("role", "asked"), [("member", True), ("excluded_full", False), ("excluded_prorate", False)]
)
def test_energy_assistance_is_asked_for_an_elderly_or_disabled_member_who_takes_part(
    role: str, asked: bool
) -> None:
    about = {"roles": {"ana": "member", "ruth": role}, "elderly_or_disabled": ["ruth"]}
    trace = _expenses(**about)
    assert _needed(trace) == ([("energy_assistance_received", None)] if asked else [])
    # A heating bill brings the allowance by itself.
    billed = _expenses({"type": "heating_cooling", "verification": "verified"}, **about)
    assert billed.outcome is P


@pytest.mark.parametrize("received", [True, False])
def test_energy_assistance_has_to_be_verified(received: bool) -> None:
    about = {"elderly_or_disabled": ["ana"], "energy_assistance": {"received": received}}
    trace = _expenses(**about)
    assert (trace.outcome, _to_verify(trace)) == (W, [("energy_assistance_received", None)])
    assert _value(trace, "deductible_expenses")["energy_assistance_received"] is received


def test_a_homeless_household_that_pays_for_shelter() -> None:
    paying = _value(_expenses({"amount": 50}, homeless=True), "deductible_expenses")
    assert (paying["homeless"], paying["homeless_shelter_costs"]) == (True, True)
    free = _value(_expenses({"amount": 0}, homeless=True), "deductible_expenses")
    assert (free["homeless"], free["homeless_shelter_costs"]) == (True, False)
    housed = _value(_expenses({"amount": 50}), "deductible_expenses")
    assert (housed["homeless"], housed["homeless_shelter_costs"]) == (False, False)


# -- resources ---------------------------------------------------------------------------


def test_every_kind_of_resource_has_a_treatment() -> None:
    counted, asked = set(), set()
    for kind in ResourceType:
        trace = _resources({"type": kind, "value": 5000}, {"type": kind, "value": 5000})
        if trace.outcome is U:
            asked.add(kind)
        elif _value(trace, "countable_resources") == 10_000:
            counted.add(kind)
    assert counted == {
        ResourceType.CASH,
        ResourceType.CHECKING,
        ResourceType.SAVINGS,
        ResourceType.CERTIFICATE_OF_DEPOSIT,
        ResourceType.STOCKS_BONDS,
    }
    assert set(ResourceType) - counted - asked == {
        ResourceType.HOME,
        ResourceType.RETIREMENT_ACCOUNT,
        ResourceType.LIFE_INSURANCE,
    }


@pytest.mark.parametrize(
    ("value", "special", "asked"),
    [(3000, False, False), (3001, False, True), (4750, True, False), (4751, True, True)],
)
def test_the_use_of_property_is_asked_only_past_the_limit(
    value: int, special: bool, asked: bool
) -> None:
    trace = _resources({"type": "other_real_property", "value": value}, elderly_or_disabled=special)
    assert _needed(trace) == ([("resource_use", None)] if asked else [])
    assert _value(trace, "countable_resources") == (None if asked else value)


def test_the_use_of_property_is_asked_when_cash_alone_is_exactly_at_the_limit() -> None:
    cash, land = {"value": 3000}, {"type": "other_real_property", "value": 1}
    trace = _resources(cash, land)
    assert (trace.outcome, _needed(trace)) == (U, [("resource_use", None)])


def test_nothing_is_asked_once_cash_alone_is_over_the_limit() -> None:
    trace = _resources(
        {"value": 3000.01}, {"type": "trust", "value": 90_000}, {"type": "trust", "value": 5}
    )
    assert (trace.outcome, _value(trace, "countable_resources")) == (P, Decimal("3000.01"))


def test_vehicles_are_left_out_by_value_one_for_each_adult_and_two_at_most() -> None:
    cars = [{"type": "vehicle", "value": v} for v in (1000, 9000, 2000)]
    roles = {p: "member" for p in ("ana", "ben", "cal", "kim")}
    ages = {"ana": 36, "ben": 18, "cal": 60, "kim": 17}
    three_adults = _resources(*cars, roles=roles, ages=ages)
    assert _value(three_adults, "countable_resources") == 1000
    one_adult = _resources(*cars, roles={"ana": "member", "kim": "member"}, ages=ages)
    assert _value(one_adult, "countable_resources") == 3000  # within the limit, so not asked
    adults = {"ana": 36, "ben": 18}
    two = _resources(*cars[:2], roles=dict.fromkeys(adults, "member"), ages=adults)
    assert _value(two, "countable_resources") == 0  # at 18 one is an adult
    no_age = _resources(cars[0], ages={"ana": None})
    assert _value(no_age, "countable_resources") == 1000


def test_a_vehicle_of_someone_on_assistance_does_not_use_up_the_exclusion() -> None:
    trace = _resources(
        {"type": "vehicle", "value": 20_000, "owners": [{"person": "ruth"}]},
        {"type": "vehicle", "value": 8000},
        roles={"ana": "member", "ruth": "member"},
        ages={"ana": 36, "ruth": 12},
        receives_assistance=["ruth"],
    )
    assert (trace.outcome, _value(trace, "countable_resources")) == (P, 0)


def test_one_burial_lot_for_each_member_is_left_out() -> None:
    lots = [{"type": "burial_space", "value": 2000}] * 3
    trace = _resources(*lots, roles={"ana": "member", "ben": "excluded_full"})
    assert _value(trace, "countable_resources") == 2000


def test_counted_resources_have_to_be_verified() -> None:
    # It can have several owners, so the record says which resource it is, not a person.
    trace = _resources({"value": 10, "verification": "unverified", "fact_id": FACT})
    assert trace.outcome is W
    assert [f.to_dict() for f in facts_to_verify(trace)] == [
        {"fact": "resource", "person": None, "fact_id": str(FACT)}
    ]
    for nothing in ({"value": 0}, {"value": 50, "owed": 60}, {"value": 900, "type": "home"}):
        assert _resources({"verification": "unverified", **nothing}).outcome is P


@pytest.mark.parametrize(
    ("claim", "outcome", "countable"),
    [
        ({"share": "0.25", "verification": "verified"}, P, 1500),
        ({"can_access": False, "verification": "verified"}, P, 0),
        ({"share": "0.25"}, W, 1500),  # 6,000 in full is over the limit, 1,500 is not
        ({"can_access": False}, W, 0),
        ({}, P, 6000),  # all of it is theirs and nothing else is claimed
    ],
)
def test_a_claim_to_own_less_has_to_be_shown_when_it_decides_the_limit(
    claim: dict[str, Any], outcome: Outcome, countable: int
) -> None:
    trace = _resources({"value": 6000, "owners": [{"person": "ana"} | claim]})
    assert (trace.outcome, _value(trace, "countable_resources")) == (outcome, countable)
    assert _to_verify(trace) == ([("resource_ownership", None)] if outcome is W else [])


def test_a_claim_that_cannot_decide_the_limit_is_not_questioned() -> None:
    trace = _resources({"value": 2900, "owners": [{"person": "ana", "share": "0.5"}]})
    assert (trace.outcome, _value(trace, "countable_resources")) == (P, 2900)


def test_shares_of_people_in_the_household_add_up_and_those_outside_do_not_count() -> None:
    def owner(person: str, share: str) -> dict[str, str]:
        return {"person": person, "share": share, "verification": "verified"}

    owners = [owner("ana", "0.3"), owner("ben", "0.2"), owner("sam", "0.5")]
    roles = {"ana": "member", "ben": "excluded_prorate", "sam": "nonmember"}
    trace = _resources({"value": 1000, "owners": owners}, roles=roles)
    assert _value(trace, "countable_resources") == 500
    assert _value(trace, "liquid_resources") == 500
    both = [owner("ana", "1"), owner("ben", "1")]  # each can draw on all of it: counted once
    joint = _resources({"value": 1000, "owners": both}, roles=roles)
    assert _value(joint, "countable_resources") == 1000


holdings = st.lists(
    st.fixed_dictionaries(
        {
            "type": st.sampled_from(ResourceType),
            "value": st.integers(0, 6000),
            "owed": st.integers(0, 2000),
            "owners": st.lists(
                st.fixed_dictionaries(
                    {
                        "person": st.sampled_from(["ana", "ruth", "sam"]),
                        "share": st.sampled_from(["0.25", "0.5", "1"]),
                        "can_access": st.booleans(),
                        "verification": st.sampled_from(["verified", "unverified"]),
                    }
                ),
                min_size=1,
                max_size=2,
            ),
        }
    ),
    max_size=5,
)


@given(holdings, st.booleans(), st.booleans())
def test_the_count_is_settled_only_when_no_answer_could_change_the_side_of_the_limit(
    items: list[dict[str, Any]], special: bool, assisted: bool
) -> None:
    about: dict[str, Any] = {
        "roles": {"ana": "member", "ruth": "member", "sam": "nonmember"},
        "ages": {"ana": 36, "ruth": 70},
        "elderly_or_disabled": special,
        "receives_assistance": ["ruth"] if assisted else [],
    }
    limit = 4750 if special else 3000
    trace = _resources(*items, **about)
    # The same household once every claim to own less has been proved, or disproved.
    proof = {"verification": "verified"}
    disproof = proof | {"share": "1", "can_access": True}

    def settled(how: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            i | {"owners": [o if o["verification"] == "verified" else o | how for o in i["owners"]]}
            for i in items
        ]

    both = (settled(proof), settled(disproof))
    counts = [_value(_resources(*v, **about), "countable_resources") for v in both]
    if trace.outcome is P:
        total = _value(trace, "countable_resources")
        for other in counts:
            assert other is None or (other > limit) == (total > limit)
    else:
        assert facts_needed(trace) or facts_to_verify(trace)
    assert 0 <= _value(trace, "liquid_resources") <= sum(i["value"] for i in items)


# -- disability --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "benefit", [b for b in DisabilityBenefit if b is not DisabilityBenefit.NONE]
)
def test_each_listed_benefit_makes_a_person_disabled_once_verified(
    benefit: DisabilityBenefit,
) -> None:
    trace = _disability(benefits=[{"benefit": benefit, "verification": "verified"}])
    assert (trace.outcome, _value(trace, "disabled")) == (P, True)
    claimed = _disability(benefits=[{"benefit": benefit}])
    assert (claimed.outcome, _to_verify(claimed)) == (W, [("disability_benefit", "ana")])


@pytest.mark.parametrize(
    ("finding", "disabled"),
    [
        ({"determined_by": DisabilitySource.SSA}, True),
        ({"determined_by": DisabilitySource.VETERANS_AFFAIRS, "va_rating_percent": 100}, True),
        ({"determined_by": DisabilitySource.VETERANS_AFFAIRS, "va_rating_percent": 90}, None),
        ({"determined_by": DisabilitySource.PHYSICIAN_STATEMENT}, None),
        ({"determined_by": DisabilitySource.SELF_REPORTED}, None),
    ],
)
def test_which_findings_are_enough(finding: dict[str, Any], disabled: bool | None) -> None:
    trace = _disability(findings=[finding | {"verification": "verified"}])
    assert _value(trace, "disabled") is disabled
    assert _needed(trace) == ([] if disabled else [("disability_benefit", "ana")])


def test_one_verified_proof_is_enough() -> None:
    trace = _disability(
        ssi={"verification": "unverified"},
        findings=[{"determined_by": "ssa"}],
        benefits=[
            {"benefit": "none"},
            {"benefit": "railroad_disability", "verification": "verified"},
        ],
    )
    assert (trace.outcome, _value(trace, "disabled")) == (P, True)


def test_an_answer_that_contradicts_another_source_has_to_be_verified() -> None:
    answer = {"benefit": "none", "verification": "discrepant", "fact_id": FACT}
    trace = _disability(findings=[{"determined_by": "self_reported"}], benefits=[answer])
    assert (trace.outcome, _to_verify(trace)) == (W, [("reported_disabled", "ana")])
    assert facts_to_verify(trace)[0].fact_id == FACT


def test_someone_asked_who_has_no_benefit_is_not_disabled() -> None:
    for findings in ([], [{"determined_by": "self_reported"}]):
        trace = _disability(findings=findings, benefits=[{"benefit": "none"}])
        assert (trace.outcome, _value(trace, "disabled")) == (P, False)
    assert _value(_disability(), "disabled") is False
