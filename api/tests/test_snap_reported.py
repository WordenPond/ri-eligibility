"""Reported income, bills, resources and disability as SNAP counts them (#113). Worked cases are
in api/golden/snap/: monthly_income, monthly_expense, expenses, resources and disability."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.golden import repository_parameters
from app.models.financial import ExpenseType, Frequency, IncomeType, ResourceType
from app.models.status import DisabilitySource
from app.rules import (
    Criterion,
    EvaluationDates,
    Evaluator,
    Outcome,
    facts_left_out,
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
        for k in (
            *("age", "under_parental_control", "in_elementary_or_high_school", "school_record"),
            "for_member",
        )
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
    given = {"roles": {"ana": "member"}, "homeless": False} | about
    facts = SnapExpensesFacts.model_validate({"items": [given_item | i for i in items]} | given)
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
                **({"for_person": "kim", "for_member": True} if kind is FOSTER else {}),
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


FOSTER = IncomeType.FOSTER_CARE


@pytest.mark.parametrize("member", [True, False])
def test_a_foster_care_payment_counts_only_for_a_member(member: bool) -> None:
    """7 CFR 273.9(b)(2)(ii), (c)(15); RICR 1.5.2(A)(2)(a)(14), 1.5.3(A)(24). The same for a
    guardianship payment."""
    trace = _income(
        type=FOSTER, amount=900, for_person="kim", for_member=member, verification="verified"
    )
    assert _value(trace, "monthly_income") == (900 if member else 0)
    assert _value(trace, "for_person") == "kim"
    assert _value(trace, "for_member") is member
    # Left out, it needs no proof.
    assert _to_verify(_income(type=FOSTER, for_person="kim", for_member=member)) == (
        [("income", "ana")] if member else []
    )


@pytest.mark.parametrize(
    "item",
    [{"type": FOSTER}, {"for_person": "kim"}],
)
def test_only_a_foster_care_payment_says_whom_it_is_for(item: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="says whom it is for"):
        _income(**item)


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
        ({"age": 17, "in_elementary_or_high_school": True}, False),
        ({"age": 18, "in_elementary_or_high_school": True}, True),
        ({"age": 17, "in_elementary_or_high_school": False}, True),
        (
            {"age": 0, "in_elementary_or_high_school": False},
            True,
        ),  # an infant can have an income too
        ({"age": 18}, True),  # at 18 nobody has to say whether they are in school
        ({"in_elementary_or_high_school": False}, True),  # nor how old someone out of school is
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
        ({}, [("age", "ana"), ("in_elementary_or_high_school", "ana")]),
        ({"age": 16}, [("in_elementary_or_high_school", "ana")]),
        ({"in_elementary_or_high_school": True}, [("age", "ana")]),
    ],
)
def test_what_decides_whether_a_childs_earnings_count_is_asked(
    about: dict[str, Any], needed: list[tuple[str, str]]
) -> None:
    trace = _income(under_parental_control=True, **about)
    assert (trace.outcome, _needed(trace)) == (U, needed)
    assert _value(trace, "monthly_income") is None
    assert _to_verify(trace) == [("income", "ana")]  # in case they count


@pytest.mark.parametrize(("in_school", "counted"), [(True, 0), (False, 100)])
def test_whether_a_working_child_is_in_school_is_settled_first_when_it_is_contradicted(
    in_school: bool, counted: int
) -> None:
    """7 CFR 273.2(f)(4)(iv)."""

    def earnings(verification: str, **about: Any) -> Criterion:
        record = {"verification": verification, "fact_id": FACT}
        child = {"under_parental_control": True, "in_elementary_or_high_school": in_school}
        given = {"age": 17, "verification": "verified", "school_record": record}
        return _income(**child | given | about)

    doubtful = earnings("discrepant")
    assert (doubtful.outcome, _value(doubtful, "monthly_income")) == (W, counted)
    assert _to_verify(doubtful) == [("in_elementary_or_high_school", "ana")]
    assert facts_to_verify(doubtful)[0].fact_id == FACT
    for settled in ("verified", "unverified"):  # otherwise the family's word is enough
        trace = earnings(settled)
        assert (trace.outcome, _value(trace, "monthly_income")) == (P, counted)
    for about in ({"age": 18}, {"under_parental_control": False}, {"type": "social_security"}):
        assert earnings("discrepant", **about).outcome is P


@pytest.mark.parametrize(("verification", "outcome"), [("verified", P), ("unverified", W)])
def test_the_hours_behind_hourly_pay_are_verified_by_their_own_record(
    verification: str, outcome: Outcome
) -> None:
    """They can be with the job while the pay is with the income."""
    job = {"verification": verification, "fact_id": FACT}
    pay = {"frequency": "hourly", "hours_per_week": 10, "verification": "verified"}
    trace = _income(**pay, hours_record=job)
    assert (trace.outcome, _value(trace, "monthly_income")) == (outcome, 4333)
    assert [f.to_dict() for f in facts_to_verify(trace)] == (
        [] if outcome is P else [{"fact": "hours_per_week", "person": "ana", "fact_id": str(FACT)}]
    )
    # Without a record of their own they are with the pay. For no pay they do not matter.
    assert _income(**pay).outcome is P
    assert _income(**pay | {"amount": "0.50"}, hours_record=job).outcome is outcome
    assert _income(**pay | {"amount": 0}, hours_record=job).outcome is P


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
    for amount, proof in ((0, P), (1, outcome)):  # only a bill of nothing has nothing to prove
        bill = {"type": kind, "amount": amount}
        assert _expense(bill, for_elderly_or_disabled=True).outcome is proof
    # Anything that contradicts another source is questionable (RICR 1.6.2(A)(1)).
    questionable = _expense(
        {"type": kind, "verification": "discrepant"}, for_elderly_or_disabled=True
    )
    assert questionable.outcome is W


@pytest.mark.parametrize(
    ("kind", "verification", "outcome"),
    [
        ("heating_cooling", "unverified", P),
        ("heating_cooling", "discrepant", W),  # questionable
        ("medical", "unverified", W),
        ("health_insurance_premium", "unverified", W),
        ("child_support_paid", "unverified", W),
    ],
)
def test_in_the_elderly_simplified_project_its_word_is_enough_for_heating_and_cooling(
    kind: str, verification: str, outcome: Outcome
) -> None:
    """RICR 1.24.5(A), (B)(1), (C)(1)."""
    bill = {"type": kind, "verification": verification}
    trace = _expense(bill, for_elderly_or_disabled=True, utilities_attested=True)
    assert (trace.outcome, _value(trace, "monthly_expense")) == (outcome, 100)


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
        ("electric", "60.00"),  # a shelter cost like the rent (RICR 1.5.7(A)(6)(e)(1)(DD))
        ("water_sewer", "60.00"),
        ("medical", "100.00"),  # 273.11(c)(2)(iii) divides only the others
        ("heating_cooling", "100.00"),  # it brings the allowance, which is never divided
        ("telephone", "100.00"),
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
        heating_or_cooling={"billed": False},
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
    ("role", "asked"), [("member", True), ("excluded_full", True), ("excluded_prorate", False)]
)
def test_energy_assistance_is_asked_where_an_elderly_or_disabled_member_brings_deductions(
    role: str, asked: bool
) -> None:
    about = {"roles": {"ana": "member", "ruth": role}, "elderly_or_disabled": ["ruth"]}
    trace = _expenses(**about)
    assert _needed(trace) == ([("energy_assistance_received", None)] if asked else [])
    # A heating bill brings the allowance by itself.
    billed = _expenses({"type": "heating_cooling", "verification": "verified"}, **about)
    assert billed.outcome is P


ENERGY = ("energy_assistance", "received", "energy_assistance_received")
HEAT = ("heating_or_cooling", "billed", "heating_or_cooling_billed")


@pytest.mark.parametrize(("question", "field", "total"), [ENERGY, HEAT])
def test_only_a_yes_to_what_brings_the_allowance_has_to_be_verified(
    question: str, field: str, total: str
) -> None:
    # Electricity can run heat or air conditioning, and energy assistance stands in for a bill.
    bill = {"type": "electric", "amount": 120}
    about = {"elderly_or_disabled": ["ana"]} if question == "energy_assistance" else {}
    bills = [] if question == "energy_assistance" else [bill]

    def answered(answer: bool, **kw: Any) -> Criterion:
        return _expenses(*bills, **about, **{question: {field: answer} | kw})

    asked = _expenses(*bills, **about)
    assert (asked.outcome, _needed(asked)) == (U, [(total, None)])
    no = answered(False)
    assert (no.outcome, _value(no, "deductible_expenses")[total]) == (P, False)
    yes = answered(True, fact_id=FACT)
    assert yes.outcome is W
    assert [f.to_dict() for f in facts_to_verify(yes)] == [
        {"fact": total, "person": None, "fact_id": str(FACT)}
    ]
    assert _value(yes, "deductible_expenses")[total] is True
    proved = answered(True, verification="verified")
    assert (proved.outcome, _value(proved, "deductible_expenses")[total]) == (P, True)


SIMPLIFIED = {"elderly_or_disabled": ["ana"], "utilities_attested": True}


@pytest.mark.parametrize("verified_only", [False, True])
@pytest.mark.parametrize(
    ("bill", "answer"),
    [
        ({"type": "heating_cooling", "amount": 80}, None),
        ({"type": "electric", "amount": 120}, {"billed": True}),
    ],
)
def test_in_the_elderly_simplified_project_its_word_brings_the_allowance(
    bill: dict[str, Any], answer: dict[str, Any] | None, verified_only: bool
) -> None:
    trace = _expenses(bill, **SIMPLIFIED, heating_or_cooling=answer, verified_only=verified_only)
    assert (trace.outcome, facts_left_out(trace)) == (P, [])
    assert _value(trace, "deductible_expenses")["heating_or_cooling_billed"] is True


@pytest.mark.parametrize(
    ("bills", "answer", "fact"),
    [
        (  # something contradicts it
            [{"type": "electric", "amount": 120}],
            {"heating_or_cooling": {"billed": True, "verification": "discrepant"}},
            "heating_or_cooling_billed",
        ),
        # Energy assistance is no cost of theirs (RICR 1.5.7(C)(2)(j)(2)).
        ([], {"energy_assistance": {"received": True}}, "energy_assistance_received"),
    ],
)
def test_in_the_elderly_simplified_project_some_answers_still_have_to_be_shown(
    bills: list[dict[str, Any]], answer: dict[str, Any], fact: str
) -> None:
    waits = _expenses(*bills, **SIMPLIFIED, **answer)
    assert (waits.outcome, _to_verify(waits)) == (W, [(fact, None)])
    without = _expenses(*bills, **SIMPLIFIED, **answer, verified_only=True)
    assert [f.fact for f in facts_left_out(without)] == [fact]
    assert _value(without, "deductible_expenses")[fact] is False


def test_heat_is_asked_about_only_when_electricity_is_the_only_sign_of_it() -> None:
    electric = {"type": "electric", "amount": 120}
    for settled in (
        [{"type": "rent", "amount": 900}],  # nothing is paid but the rent
        [electric | {"amount": 0}],
        [electric, {"type": "heating_cooling", "amount": 80, "verification": "verified"}],
    ):
        assert _expenses(*settled).outcome is P
    # With the allowance settled, energy assistance does not matter.
    special = {"elderly_or_disabled": ["ana"]}
    heated = {"heating_or_cooling": {"billed": True, "verification": "verified"}}
    assert _expenses(electric, **special, **heated).outcome is P
    both = _expenses(electric, **special)
    assert _needed(both) == [
        ("heating_or_cooling_billed", None),
        ("energy_assistance_received", None),
    ]


def test_bills_not_verified_yet_are_left_out_when_only_verified_ones_count() -> None:
    bills = (
        {"type": "medical", "amount": 90, "fact_id": FACT},
        {"type": "medical", "amount": 60, "verification": "verified"},
        {"type": "heating_cooling", "amount": 80},
        {"type": "electric", "amount": 50},
        {"type": "rent", "amount": 700},  # needs no proof
    )
    about = {
        "elderly_or_disabled": ["ana"],
        "heating_or_cooling": {"billed": False},
        "energy_assistance": {"received": True},
    }
    reported, proved = (_expenses(*bills, **about, verified_only=only) for only in (False, True))
    assert (reported.outcome, proved.outcome) == (W, P)
    assert facts_left_out(reported) == []
    assert [(f.fact, f.person) for f in facts_left_out(proved)] == [
        ("expense", "ana"),
        ("expense", "ana"),
        ("energy_assistance_received", None),
    ]
    assert facts_left_out(proved)[0].fact_id == FACT
    kept = {
        "medical": (150, 60),
        "heating_or_cooling_billed": (True, False),
        "energy_assistance_received": (False, False),
        "other_utilities": (50, 50),
        "rent_or_mortgage": (700, 700),
    }
    for name, values in kept.items():
        totals = [_value(t, "deductible_expenses")[name] for t in (reported, proved)]
        assert tuple(totals) == values, name
    # What nobody has answered is still asked for.
    open_bill = _expenses({"frequency": "annually"}, verified_only=True)
    assert (open_bill.outcome, facts_left_out(open_bill)) == (U, [])


def test_a_homeless_household_that_pays_for_shelter() -> None:
    paying = _value(_expenses({"amount": 50}, homeless=True), "deductible_expenses")
    assert (paying["homeless"], paying["homeless_shelter_costs"]) == (True, True)
    free = _value(_expenses({"amount": 0}, homeless=True), "deductible_expenses")
    assert (free["homeless"], free["homeless_shelter_costs"]) == (True, False)
    housed = _value(_expenses({"amount": 50}), "deductible_expenses")
    assert (housed["homeless"], housed["homeless_shelter_costs"]) == (False, False)


@pytest.mark.parametrize(
    ("kind", "pays"),
    [
        ("electric", True),
        ("water_sewer", True),
        ("telephone", True),
        ("heating_cooling", True),
        ("dependent_care", False),
        ("child_support_paid", False),
    ],
)
def test_utilities_are_shelter_costs_of_a_homeless_household_too(kind: str, pays: bool) -> None:
    trace = _expenses(
        {"type": kind, "verification": "verified"},
        homeless=True,
        heating_or_cooling={"billed": False},
    )
    assert _value(trace, "deductible_expenses")["homeless_shelter_costs"] is pays


@pytest.mark.parametrize(
    ("bills", "asked"),
    [
        ([], False),
        ([("rent", 205)], True),
        # Above the homeless amount too: what is deducted of it can be less (C1, #152).
        ([("rent", "205.66")], True),
        ([("rent", 150), ("water_sewer", 60)], True),
        ([("rent", 180), ("telephone", 9)], True),
        ([("water_sewer", 60)], True),
        ([("telephone", 9)], True),
        ([("heating_cooling", 5)], True),
        ([("dependent_care", 100)], False),  # no shelter cost
    ],
)
def test_whether_they_are_homeless_is_asked_when_they_pay_for_shelter(
    bills: list[tuple[str, object]], asked: bool
) -> None:
    items = [{"type": k, "amount": amount, "verification": "verified"} for k, amount in bills]
    trace = _expenses(*items, homeless=None)
    assert _needed(trace) == ([("homeless", None)] if asked else [])
    assert trace.outcome is (U if asked else P)
    assert _value(trace, "deductible_expenses")["homeless"] is False


def test_any_shelter_cost_raises_the_question_whether_the_household_is_homeless() -> None:
    """Even with the utility allowance, the excess shelter deduction can be smaller than the
    homeless shelter deduction (C1, #152)."""

    def needed(**about: Any) -> list[tuple[str, str | None]]:
        return _needed(_expenses({"amount": 50}, homeless=None, **about))

    received = {"energy_assistance": {"received": True, "verification": "verified"}}
    assert needed(elderly_or_disabled=["ana"], **received) == [("homeless", None)]
    assert needed(**received) == [("homeless", None)]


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
        ResourceType.BURIAL_SPACE,  # one lot is left out and the other counts: nothing to ask
    }
    lots = _resources(
        {"type": "burial_space", "value": 5000}, {"type": "burial_space", "value": 5000}
    )
    assert _value(lots, "countable_resources") == 5000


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
    # Land that would bring $1,500 or less is left out, whatever it is for (#183).
    cash, land = {"value": 3000}, {"type": "other_real_property", "value": 1501}
    trace = _resources(cash, land)
    assert (trace.outcome, _needed(trace)) == (U, [("resource_use", None)])


def test_nothing_is_asked_once_cash_alone_is_over_the_limit() -> None:
    trace = _resources(
        {"value": 3000.01}, {"type": "trust", "value": 90_000}, {"type": "trust", "value": 5}
    )
    assert (trace.outcome, _value(trace, "countable_resources")) == (P, Decimal("3000.01"))


def test_vehicles_are_left_out_by_value_one_for_each_adult_and_two_at_most() -> None:
    cars = [{"type": "vehicle", "value": v} for v in (1600, 9000, 1700)]
    about = {"elderly_or_disabled": True}
    roles = {p: "member" for p in ("ana", "ben", "cal", "kim")}
    ages = {"ana": 36, "ben": 18, "cal": 60, "kim": 17}
    three_adults = _resources(*cars, roles=roles, ages=ages, **about)
    assert _value(three_adults, "countable_resources") == 1600
    one_adult = _resources(*cars, roles={"ana": "member", "kim": "member"}, ages=ages, **about)
    assert _value(one_adult, "countable_resources") == 3300  # within the limit, so not asked
    adults = {"ana": 36, "ben": 18}
    two = _resources(*cars[:2], roles=dict.fromkeys(adults, "member"), ages=adults)
    assert _value(two, "countable_resources") == 0  # at 18 one is an adult
    no_age = _resources(cars[0], ages={"ana": None})
    assert _value(no_age, "countable_resources") == 1600


@pytest.mark.parametrize(
    ("car", "counts"),
    [
        ({"value": 1500}, 0),  # selling it would bring no significant return
        ({"value": 1501}, 1501),
        ({"value": 20_000, "owed": 18_500}, 0),  # nor would selling this one
        ({"value": 20_000, "owed": 18_000}, 15_350),  # over $4,650, whatever is owed on it
        ({"value": 6000, "owed": 4000}, 2000),  # more than the 1,350 over $4,650
        ({"value": 4650, "owed": 3000}, 1650),
        # A proved half of it: 10,000 less 2,325, rather than the 6,000 it would sell for.
        (
            {
                "value": 20_000,
                "owed": 8000,
                "owners": [{"person": "ana", "share": "0.5", "verification": "verified"}],
            },
            7675,
        ),
        # What half of it would bring is not significant.
        (
            {
                "value": 2800,
                "owners": [{"person": "ana", "share": "0.5", "verification": "verified"}],
            },
            0,
        ),
    ],
)
def test_what_another_vehicle_counts_for(car: dict[str, Any], counts: int) -> None:
    # The first car is the one an adult may have: it would count for more than any other.
    trace = _resources({"type": "vehicle", "value": 50_000}, {"type": "vehicle"} | car)
    assert _value(trace, "resource[0]")["counts_for"] == 0
    described = _value(trace, "resource[1]")
    assert (described["counts_for"], described["value"]) == (counts, car["value"])
    over = counts > 3000  # then it depends on what the vehicle is used for
    assert _needed(trace) == ([("resource_use", None)] if over else [])
    assert _value(trace, "countable_resources") == (None if over else counts)


def test_the_vehicle_left_out_is_the_one_that_would_count_for_most() -> None:
    trace = _resources(
        {"type": "vehicle", "value": 30_000, "owed": 29_000},  # would bring nothing to speak of
        {"type": "vehicle", "value": 9000},
    )
    assert (trace.outcome, _value(trace, "countable_resources")) == (P, 0)


def test_a_vehicle_not_worth_selling_needs_no_proof() -> None:
    trace = _resources({"type": "vehicle", "value": 900, "verification": "unverified"}, ages={})
    assert (trace.outcome, _value(trace, "countable_resources")) == (P, 0)


def test_a_vehicle_of_someone_on_assistance_does_not_use_up_the_exclusion() -> None:
    trace = _resources(
        {"type": "vehicle", "value": 20_000, "owners": [{"person": "ruth"}]},
        {"type": "vehicle", "value": 8000},
        roles={"ana": "member", "ruth": "member"},
        ages={"ana": 36, "ruth": 12},
        receives_assistance=["ruth"],
    )
    assert (trace.outcome, _value(trace, "countable_resources")) == (P, 0)


def test_what_someone_owns_counts_until_it_is_known_whether_ri_works_covers_them() -> None:
    def owned(value: int, *persons: str, **about: Any) -> Criterion:
        return _resources(
            *({"value": value, "owners": [{"person": p}]} for p in persons),
            roles={"ana": "member", "ruth": "member"},
            ages={"ana": 36, "ruth": 12},
            **about,
        )

    unsure = {"may_receive_assistance": ["ruth"]}
    over = owned(4000, "ruth", **unsure)
    assert (over.outcome, _needed(over)) == (U, [("receives_tanf", "ruth")])
    assert _value(over, "countable_resources") is None
    # Not asked where it could not matter: within the limit, or nothing of hers counts.
    assert _value(owned(1500, "ana", "ruth", **unsure), "countable_resources") == 3000
    assert _value(owned(4000, "ana", **unsure), "countable_resources") == 4000
    # Once answered: hers count in full, or not at all.
    assert _value(owned(4000, "ruth"), "countable_resources") == 4000
    covered = owned(4000, "ruth", receives_assistance=["ruth"])
    assert _value(covered, "countable_resources") == 0


@pytest.mark.parametrize("covered", [True, False])
def test_whom_the_ri_works_grant_covers_is_settled_where_it_decides_the_limit(
    covered: bool,
) -> None:
    def owned(value: int) -> Criterion:
        return _resources(
            {"value": value, "owners": [{"person": "ruth"}]},
            roles={"ana": "member", "ruth": "member"},
            ages={"ana": 36, "ruth": 12},
            may_receive_assistance=["ruth"],
            coverage={"ruth": {"covered": covered, "verification": "discrepant", "fact_id": FACT}},
        )

    over = owned(4000)
    assert (over.outcome, over.reason_codes()) == (W, [])
    assert [f.to_dict() for f in facts_to_verify(over)] == [
        {"fact": "receives_tanf", "person": "ruth", "fact_id": str(FACT)}
    ]
    assert owned(3000).outcome is P  # within the limit either way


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


@pytest.mark.parametrize("share", ["1", "0.25"])
def test_whose_something_is_gets_settled_where_it_decides_the_limit(share: str) -> None:
    """Another source says otherwise: it may be all theirs, or not theirs at all."""

    def owned(value: int, verification: str) -> Criterion:
        owner = {"person": "ana", "share": share, "verification": verification}
        return _resources({"value": value, "owners": [owner]})

    assert (owned(6000, "discrepant").outcome, _to_verify(owned(6000, "discrepant"))) == (
        W,
        [("resource_ownership", None)],
    )
    assert owned(6000, "verified").outcome is P
    assert owned(2900, "discrepant").outcome is P  # within the limit, whosever it is


def test_the_owner_in_doubt_is_the_one_to_settle() -> None:
    claims = {"ana": "verified", "ben": "unverified", "ruth": "discrepant"}
    owners = [
        {"person": p, "share": "0.1", "verification": v, "fact_id": uuid.UUID(int=n)}
        for n, (p, v) in enumerate(claims.items())
    ]
    trace = _resources({"value": 9000, "owners": owners}, roles=dict.fromkeys(claims, "member"))
    assert (trace.outcome, [f.fact_id for f in facts_to_verify(trace)]) == (W, [uuid.UUID(int=2)])


def test_the_share_to_show_is_the_one_that_is_not_verified() -> None:
    shares = [
        {"person": "ana", "share": "0.25", "verification": "verified"},
        {"person": "ben", "share": "0.25", "verification": "unverified", "fact_id": FACT},
    ]
    both = {"ana": "member", "ben": "member"}
    trace = _resources({"value": 5000, "owners": shares}, roles=both)
    assert [f.fact_id for f in facts_to_verify(trace)] == [FACT]


def test_something_reported_as_worth_nothing_is_settled_if_another_source_says_otherwise() -> None:
    account = {"type": "savings", "value": 0, "verification": "discrepant"}

    def owned(**by: Any) -> Criterion:
        return _resources(account | {"owners": [{"person": "ana"} | by]})

    # It matters if it is hers, or if nobody has shown that she can't get at it.
    for theirs in ({"verification": "verified"}, {"can_access": False}):
        trace = owned(**theirs)
        assert (trace.outcome, _to_verify(trace)) == (W, [("resource", None)])
    assert owned(can_access=False, verification="verified").outcome is P
    # Nor does it matter if nobody says otherwise, or if SNAP never counts it.
    for other in ({"verification": "unverified"}, {"type": "home"}):
        assert _resources(account | other).outcome is P


def test_a_car_worth_nothing_does_not_use_up_the_exclusion() -> None:
    wreck = {"type": "vehicle", "value": 0}
    doubted = wreck | {"verification": "discrepant"}
    assert _resources(wreck, doubted).outcome is P
    assert _resources(doubted, doubted).outcome is W  # one adult can keep only one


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


@given(holdings, st.booleans(), st.booleans(), st.sampled_from([[], ["ruth"]]))
def test_the_count_is_settled_only_when_no_answer_could_change_the_side_of_the_limit(
    items: list[dict[str, Any]], special: bool, assisted: bool, unsure: list[str]
) -> None:
    about: dict[str, Any] = {
        "roles": {"ana": "member", "ruth": "member", "sam": "nonmember"},
        "ages": {"ana": 36, "ruth": 70},
        "elderly_or_disabled": special,
        "receives_assistance": ["ruth"] if assisted else [],
        "may_receive_assistance": [] if assisted else unsure,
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
    # And once someone has said whether RI Works covers her.
    said = [about | {"may_receive_assistance": []}]
    said += [said[0] | {"receives_assistance": ["ruth"]}] if unsure else []
    counts = [_value(_resources(*v, **a), "countable_resources") for v in both for a in said]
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


def test_the_trace_names_the_record_of_an_answer_that_is_not_verified() -> None:
    trace = _disability(benefits=[{"benefit": "none", "fact_id": FACT}])
    used = [i.fact_id for n in trace.walk() for i in n.inputs if i.name == "reported_disabled"]
    assert (trace.outcome, used) == (P, [FACT])


def test_of_two_answers_the_one_in_doubt_is_settled() -> None:
    answers = [
        {"benefit": "none"},
        {"benefit": "none", "verification": "discrepant", "fact_id": FACT},
    ]
    trace = _disability(benefits=answers)
    assert (trace.outcome, [f.fact_id for f in facts_to_verify(trace)]) == (W, [FACT])


def test_a_finding_in_doubt_is_settled_unless_it_is_verified_that_they_have_no_benefit() -> None:
    finding = {"determined_by": "self_reported", "verification": "discrepant", "fact_id": FACT}
    for verification, outcome in (("unverified", W), ("verified", P)):
        none = {"benefit": "none", "verification": verification}
        trace = _disability(findings=[finding], benefits=[none])
        assert (trace.outcome, _value(trace, "disabled")) == (outcome, False)
        assert [f.fact_id for f in facts_to_verify(trace)] == ([FACT] if outcome is W else [])


def test_someone_asked_who_has_no_benefit_is_not_disabled() -> None:
    for findings in ([], [{"determined_by": "self_reported"}]):
        trace = _disability(findings=findings, benefits=[{"benefit": "none"}])
        assert (trace.outcome, _value(trace, "disabled")) == (P, False)
    assert _value(_disability(), "disabled") is False
