"""Financial evidence: employment, income, expenses and resources against real Postgres."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Literal

import pytest
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.crypto import CryptoError
from app.db.temporal import EvidenceSource
from app.facts import DataClass, FactTypeRegistry, FactValidationError, classified
from app.models.financial import (
    ExpenseType,
    Frequency,
    IncomeType,
    Resource,
    ResourceType,
)
from app.models.household import Address
from app.models.person import Person, PersonStatus
from app.services import financial as financial_module
from app.services.evidence import Provenance
from app.services.financial import FinancialError, FinancialEvidence, account_context, is_fti
from tests.db_helpers import RegisterFacts, fti_access

pytestmark = pytest.mark.db

SELF = Provenance(source=EvidenceSource.SELF_ATTESTED)
IRS = Provenance(source=EvidenceSource.FDSH_IRS)
START = date(2026, 1, 1)
MID = date(2026, 6, 1)
D = Decimal
# Synthetic account number (not a real format for any institution).
ACCOUNT = "0000-1111-2222-3456"


class AlimonyV1(BaseModel):
    """Program detail on income: alimony under a pre-2019 divorce counts for MAGI."""

    model_config = ConfigDict(extra="forbid")
    divorce_year: int = classified(DataClass.PII, ge=1900, le=2100)
    payer_relationship: Literal["former_spouse", "other"] = classified(DataClass.PII)


@pytest.fixture
def fin(db_session: Session, register_facts: RegisterFacts) -> FinancialEvidence:
    registry = FactTypeRegistry()
    registry.register("alimony_detail", 1, AlimonyV1, "test")
    register_facts(registry)
    db_session.commit()
    return FinancialEvidence(db_session, registry=registry)


def _people(db: Session, n: int) -> list[uuid.UUID]:
    people = [Person(status=PersonStatus.ACTIVE) for _ in range(n)]
    db.add_all(people)
    db.commit()
    return [p.id for p in people]


def _db_error(fin: FinancialEvidence, constraint: str, call: Any) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        call()
    fin.session.rollback()


# -- employment and income -----------------------------------------------------------------


def test_job_with_hourly_wages(fin: FinancialEvidence) -> None:
    (p,) = _people(fin.session, 1)
    job = fin.record_employment(p, " Synthetic Grocery ", SELF, START, hours_per_week=D("30"))
    wages = fin.record_income(
        p,
        IncomeType.WAGES,
        D("15.50"),
        Frequency.HOURLY,
        SELF,
        START,
        hours_per_week=D("30"),
        employment=job,
    )
    fin.session.commit()
    (found_job,) = fin.jobs_of(p, MID)
    assert found_job.employer_name == "Synthetic Grocery"
    assert found_job.self_employed is False
    (found,) = fin.incomes_of(p, MID)
    assert found.id == wages.id
    assert (found.amount, found.frequency, found.hours_per_week) == (
        D("15.50"),
        Frequency.HOURLY,
        D("30.00"),
    )
    assert found.employment_lineage_id == job.lineage_id
    assert found.attributes == {} and found.attributes_type is None
    assert fin.incomes_of(p, date(2025, 12, 31)) == []


def test_self_employment_income_with_business_expenses(fin: FinancialEvidence) -> None:
    (p,) = _people(fin.session, 1)
    business = fin.record_employment(p, "Synthetic Lawn Care", SELF, START, self_employed=True)
    row = fin.record_income(
        p,
        IncomeType.SELF_EMPLOYMENT,
        D("2400.00"),
        Frequency.MONTHLY,
        SELF,
        START,
        business_expenses=D("650.00"),
        employment=business,
    )
    fin.session.commit()
    assert row.business_expenses == D("650.00")
    assert row.employment_lineage_id == business.lineage_id


def test_rental_income_with_business_expenses(fin: FinancialEvidence) -> None:
    """Rent counts after the cost of doing business, like self-employment (#148)."""
    (p,) = _people(fin.session, 1)
    row = fin.record_income(
        p,
        IncomeType.RENTAL,
        D("900.00"),
        Frequency.MONTHLY,
        SELF,
        START,
        business_expenses=D("250.00"),
    )
    fin.session.commit()
    assert row.business_expenses == D("250.00")


def test_unearned_income_needs_no_job(fin: FinancialEvidence) -> None:
    (p,) = _people(fin.session, 1)
    fin.record_income(
        p, IncomeType.SSI, D("994.00"), Frequency.MONTHLY, SELF, START, payer_name="SSA"
    )
    fin.record_income(
        p, IncomeType.LUMP_SUM, D("1000.00"), Frequency.ONE_TIME, SELF, START, date(2026, 2, 1)
    )
    fin.session.commit()
    assert {i.income_type for i in fin.incomes_of(p, START)} == {
        IncomeType.SSI,
        IncomeType.LUMP_SUM,
    }
    assert [i.income_type for i in fin.incomes_of(p, MID)] == [IncomeType.SSI]


def test_pay_raise_is_a_change_that_keeps_history(fin: FinancialEvidence) -> None:
    (p,) = _people(fin.session, 1)
    wages = fin.record_income(p, IncomeType.WAGES, D("1200.00"), Frequency.BIWEEKLY, SELF, START)
    fin.session.commit()
    fin.income.change(wages.lineage_id, date(2026, 4, 1), SELF, amount=D("1300.00"))
    fin.session.commit()
    assert [i.amount for i in fin.incomes_of(p, date(2026, 3, 31))] == [D("1200.00")]
    assert [i.amount for i in fin.incomes_of(p, date(2026, 4, 1))] == [D("1300.00")]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"amount": D("-1")}, "amount cannot be negative"),
        ({"frequency": Frequency.HOURLY}, "required exactly for hourly"),
        ({"hours_per_week": D("20")}, "required exactly for hourly"),
        ({"frequency": Frequency.HOURLY, "hours_per_week": D("169")}, "between 0 and 168"),
        ({"business_expenses": D("10")}, "only to self-employment"),
        ({"income_type": IncomeType.FOSTER_CARE}, "says whom it is for"),
        ({"for_person_id": uuid.uuid4()}, "says whom it is for"),
        (
            {"income_type": IncomeType.SELF_EMPLOYMENT, "business_expenses": D("-1")},
            "business expenses cannot be negative",
        ),
    ],
)
def test_income_input_errors(fin: FinancialEvidence, kwargs: dict[str, Any], message: str) -> None:
    (p,) = _people(fin.session, 1)
    args: dict[str, Any] = {
        "income_type": IncomeType.WAGES,
        "amount": D("100"),
        "frequency": Frequency.WEEKLY,
    }
    args.update(kwargs)
    with pytest.raises(FinancialError, match=message):
        fin.record_income(
            p,
            args.pop("income_type"),
            args.pop("amount"),
            args.pop("frequency"),
            SELF,
            START,
            **args,
        )


def test_a_foster_care_payment_is_for_someone_else(fin: FinancialEvidence) -> None:
    a, b = _people(fin.session, 2)
    foster = (IncomeType.FOSTER_CARE, D("900"), Frequency.MONTHLY, SELF, START)
    with pytest.raises(FinancialError, match="someone other than who gets it"):
        fin.record_income(a, *foster, for_person_id=a)
    row = fin.record_income(a, *foster, for_person_id=b)
    assert (row.person_id, row.for_person_id) == (a, b)


def test_the_database_keeps_whom_a_payment_is_for_with_foster_care(
    fin: FinancialEvidence,
) -> None:
    a, b = _people(fin.session, 2)
    row = fin.record_income(a, IncomeType.WAGES, D("100"), Frequency.WEEKLY, SELF, START)
    fin.session.commit()
    with pytest.raises(IntegrityError, match="for_person_iff_foster_care"):
        fin.income.correct(row.fact_id, SELF, for_person_id=b)


def test_income_must_link_to_the_right_employment(fin: FinancialEvidence) -> None:
    a, b = _people(fin.session, 2)
    job = fin.record_employment(a, "Synthetic Grocery", SELF, START)
    business = fin.record_employment(a, "Synthetic Lawn Care", SELF, START, self_employed=True)
    fin.session.commit()
    cases = [
        (b, IncomeType.WAGES, job, "earner's own employment"),
        (a, IncomeType.SSI, job, "only earned income"),
        (a, IncomeType.SELF_EMPLOYMENT, job, "self-employment income must link"),
        (a, IncomeType.WAGES, business, "self-employment income must link"),
    ]
    for person, kind, employment, message in cases:
        with pytest.raises(FinancialError, match=message):
            fin.record_income(
                person, kind, D("1"), Frequency.WEEKLY, SELF, START, employment=employment
            )


def test_employment_input_errors(fin: FinancialEvidence) -> None:
    (p,) = _people(fin.session, 1)
    with pytest.raises(FinancialError, match="employer name"):
        fin.record_employment(p, "  ", SELF, START)
    with pytest.raises(FinancialError, match="between 0 and 168"):
        fin.record_employment(p, "X", SELF, START, hours_per_week=D("-1"))


def test_database_enforces_income_and_employment_rules(fin: FinancialEvidence) -> None:
    (p,) = _people(fin.session, 1)
    base = {
        "person_id": p,
        "income_type": IncomeType.WAGES,
        "amount": D("1"),
        "frequency": Frequency.WEEKLY,
        "hours_per_week": None,
        "business_expenses": None,
        "employment_lineage_id": None,
        "payer_name": None,
        "attributes_type": None,
        "attributes_version": None,
        "attributes": {},
    }
    for change, constraint in [
        ({"amount": D("-1")}, "amount_non_negative"),
        ({"frequency": Frequency.HOURLY}, "hours_iff_hourly"),
        ({"frequency": Frequency.HOURLY, "hours_per_week": D("200")}, "hours_range"),
        ({"business_expenses": D("1")}, "business_expenses_income_types"),
        (
            {"income_type": IncomeType.SSI, "employment_lineage_id": uuid.uuid4()},
            "employment_only_earned",
        ),
    ]:
        _db_error(fin, constraint, lambda c=change: fin.income.record(SELF, START, **{**base, **c}))
    _db_error(
        fin,
        "ck_employment_hours_range",
        lambda: fin.employment.record(
            SELF,
            START,
            person_id=p,
            employer_name="X",
            self_employed=False,
            hours_per_week=D("170"),
            start_date=None,
            attributes={},
            attributes_type=None,
            attributes_version=None,
        ),
    )


# -- registered attributes -------------------------------------------------------------------


def test_program_attributes_are_validated_and_typed(fin: FinancialEvidence) -> None:
    (p,) = _people(fin.session, 1)
    detail = {"divorce_year": 2015, "payer_relationship": "former_spouse"}
    row = fin.record_income(
        p,
        IncomeType.ALIMONY_RECEIVED,
        D("500"),
        Frequency.MONTHLY,
        SELF,
        START,
        attributes=("alimony_detail", detail),
    )
    fin.session.commit()
    assert (row.attributes_type, row.attributes_version, row.attributes) == (
        "alimony_detail",
        1,
        detail,
    )
    with pytest.raises(FactValidationError, match="divorce_year"):
        fin.record_income(
            p,
            IncomeType.ALIMONY_RECEIVED,
            D("1"),
            Frequency.MONTHLY,
            SELF,
            START,
            attributes=("alimony_detail", {"payer_relationship": "other"}),
        )


def test_database_requires_attributes_to_be_typed(fin: FinancialEvidence) -> None:
    (p,) = _people(fin.session, 1)
    base = {
        "person_id": p,
        "expense_type": ExpenseType.MEDICAL,
        "amount": D("1"),
        "frequency": Frequency.MONTHLY,
        "for_person_id": None,
        "address_id": None,
    }
    for attrs, constraint in [
        (
            {"attributes_type": None, "attributes_version": None, "attributes": {"x": 1}},
            "attributes_typed",
        ),
        (
            {"attributes_type": "alimony_detail", "attributes_version": None, "attributes": {}},
            "attributes_typed",
        ),
        (
            {"attributes_type": None, "attributes_version": None, "attributes": [1]},
            "attributes_typed",
        ),
        (
            {"attributes_type": "unregistered", "attributes_version": 1, "attributes": {}},
            "fk_expense_attributes_fact_type",
        ),
    ]:
        _db_error(
            fin, constraint, lambda a=attrs: fin.expenses.record(SELF, START, **{**base, **a})
        )


# -- expenses --------------------------------------------------------------------------------


def test_expenses(fin: FinancialEvidence) -> None:
    parent, child = _people(fin.session, 2)
    home = Address(
        line1="1 SYNTHETIC WAY",
        city="PROVIDENCE",
        state="RI",
        zip5="02903",
        usps_validated=False,
        normalized_key="1 SYNTHETIC WAY||PROVIDENCE|RI|02903",
    )
    fin.session.add(home)
    fin.session.flush()
    rent = fin.record_expense(
        parent, ExpenseType.RENT, D("1450.00"), Frequency.MONTHLY, SELF, START, address_id=home.id
    )
    care = fin.record_expense(
        parent,
        ExpenseType.DEPENDENT_CARE,
        D("120.00"),
        Frequency.WEEKLY,
        SELF,
        START,
        for_person_id=child,
    )
    fin.session.commit()
    assert {e.id for e in fin.expenses_paid_by(parent, MID)} == {rent.id, care.id}
    assert care.for_person_id == child and rent.address_id == home.id
    assert fin.expenses_paid_by(child, MID) == []


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"amount": D("-5")}, "amount cannot be negative"),
        ({"frequency": Frequency.HOURLY}, "cannot be hourly"),
        ({"expense_type": ExpenseType.RENT, "for_person": True}, "name a beneficiary"),
        ({"expense_type": ExpenseType.MEDICAL, "address": True}, "name an address"),
    ],
)
def test_expense_input_errors(fin: FinancialEvidence, kwargs: dict[str, Any], message: str) -> None:
    a, b = _people(fin.session, 2)
    extra: dict[str, Any] = {}
    if kwargs.pop("for_person", False):
        extra["for_person_id"] = b
    if kwargs.pop("address", False):
        extra["address_id"] = uuid.uuid4()
    args = {
        "expense_type": ExpenseType.MEDICAL,
        "amount": D("10"),
        "frequency": Frequency.MONTHLY,
        **kwargs,
    }
    with pytest.raises(FinancialError, match=message):
        fin.record_expense(
            a, args["expense_type"], args["amount"], args["frequency"], SELF, START, **extra
        )


def test_database_rejects_hourly_or_negative_expenses(fin: FinancialEvidence) -> None:
    (p,) = _people(fin.session, 1)
    base = {
        "person_id": p,
        "expense_type": ExpenseType.MEDICAL,
        "amount": D("1"),
        "frequency": Frequency.MONTHLY,
        "for_person_id": None,
        "address_id": None,
        "attributes_type": None,
        "attributes_version": None,
        "attributes": {},
    }
    _db_error(
        fin,
        "ck_expense_not_hourly",
        lambda: fin.expenses.record(SELF, START, **{**base, "frequency": Frequency.HOURLY}),
    )
    _db_error(
        fin,
        "ck_expense_amount_non_negative",
        lambda: fin.expenses.record(SELF, START, **{**base, "amount": D("-1")}),
    )


# -- resources -------------------------------------------------------------------------------


def test_joint_account_is_encrypted_and_shared(fin: FinancialEvidence) -> None:
    a, b = _people(fin.session, 2)
    acct = fin.create_resource(
        ResourceType.CHECKING,
        D("2500.00"),
        {a: D("0.5"), b: D("0.5")},
        SELF,
        START,
        institution_name="Synthetic Credit Union",
        account_number=ACCOUNT,
    )
    fin.session.commit()
    stored = fin.session.execute(
        text("SELECT account_number_ciphertext, account_last4 FROM resource_valuation")
    ).one()
    assert "000011112222" not in stored.account_number_ciphertext
    assert stored.account_last4 == "3456"
    (mine,) = fin.resources_of(a, MID)
    (theirs,) = fin.resources_of(b, MID)
    assert mine.resource_id == theirs.resource_id == acct.id
    assert mine.ownership.ownership_share == D("0.5000")
    assert mine.valuation.fair_market_value == D("2500.00")
    assert fin.reveal_account_number(mine.valuation) == "0000111122223456"
    # The ciphertext is bound to this resource: it will not decrypt for another one.
    with pytest.raises(CryptoError):
        fin.cipher.decrypt(stored.account_number_ciphertext, account_context(uuid.uuid4()))


def test_resource_without_account_number(fin: FinancialEvidence) -> None:
    (p,) = _people(fin.session, 1)
    car = fin.create_resource(
        ResourceType.VEHICLE, D("8000"), {p: D("1")}, SELF, START, encumbrance=D("3000")
    )
    fin.session.commit()
    valuation = fin.valuation(car.id, MID)
    assert valuation is not None
    assert valuation.encumbrance == D("3000.00")
    assert fin.reveal_account_number(valuation) is None


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"owners": {}}, "at least one owner"),
        ({"shares": [D("0.6"), D("0.5")]}, "more than 100%"),
        ({"shares": [D("0")]}, "more than 0 and at most 1"),
        ({"shares": [D("1.5")]}, "more than 0 and at most 1"),
        ({"fair_market_value": D("-1")}, "fair market value cannot be negative"),
        ({"encumbrance": D("-1")}, "encumbrance cannot be negative"),
        ({"cash_surrender_value": D("-1")}, "cash surrender value cannot be negative"),
        (
            {"resource_type": ResourceType.VEHICLE, "account_number": "12345678"},
            "only financial accounts",
        ),
        ({"account_number": "12#45"}, "4 to 34 letters or digits"),
        ({"account_number": "123"}, "4 to 34 letters or digits"),
    ],
)
def test_resource_input_errors_create_nothing(
    fin: FinancialEvidence, kwargs: dict[str, Any], message: str
) -> None:
    a, b = _people(fin.session, 2)
    shares = kwargs.pop("shares", [D("1")])
    owners = kwargs.pop("owners", dict(zip([a, b], shares, strict=False)))
    args: dict[str, Any] = {
        "resource_type": ResourceType.SAVINGS,
        "fair_market_value": D("100"),
        **kwargs,
    }
    with pytest.raises(FinancialError, match=message):
        fin.create_resource(
            args.pop("resource_type"), args.pop("fair_market_value"), owners, SELF, START, **args
        )
    assert fin.session.scalar(select(func.count()).select_from(Resource)) == 0


def test_adding_an_owner_respects_the_remaining_share(fin: FinancialEvidence) -> None:
    a, b, c = _people(fin.session, 3)
    house = fin.create_resource(ResourceType.HOME, D("300000"), {a: D("0.5")}, SELF, START)
    fin.session.commit()
    fin.add_owner(house.id, b, D("0.5"), SELF, MID, can_access=False)
    fin.session.commit()
    with pytest.raises(FinancialError, match="more than 100%"):
        fin.add_owner(house.id, c, D("0.01"), SELF, MID)
    (owned,) = fin.resources_of(b, MID)
    assert owned.ownership.can_access is False
    assert fin.resources_of(b, date(2026, 5, 31)) == []
    # An ownership dated before the resource was valued shows nothing for that date.
    fin.add_owner(house.id, c, D("0.25"), SELF, date(2025, 6, 1))
    fin.session.commit()
    assert fin.resources_of(c, date(2025, 7, 1)) == []
    assert len(fin.resources_of(c, START)) == 1


def test_revaluation_keeps_history_and_the_account_number(fin: FinancialEvidence) -> None:
    (p,) = _people(fin.session, 1)
    acct = fin.create_resource(
        ResourceType.SAVINGS, D("1000"), {p: D("1")}, SELF, START, account_number=ACCOUNT
    )
    fin.session.commit()
    after = fin.revalue(acct.id, date(2026, 3, 1), SELF, fair_market_value=D("1500"))
    fin.session.commit()
    before = fin.valuation(acct.id, date(2026, 2, 28))
    assert before is not None and before.fair_market_value == D("1000.00")
    assert after.fair_market_value == D("1500.00")
    assert fin.reveal_account_number(after) == "0000111122223456"
    with pytest.raises(FinancialError, match="nothing to change"):
        fin.revalue(acct.id, MID, SELF)
    with pytest.raises(FinancialError, match="no valuation on that date"):
        fin.revalue(acct.id, date(2025, 1, 1), SELF, fair_market_value=D("1"))
    with pytest.raises(FinancialError, match="encumbrance cannot be negative"):
        fin.revalue(acct.id, MID, SELF, encumbrance=D("-1"))
    fin.revalue(acct.id, MID, SELF, encumbrance=D("10"), cash_surrender_value=D("0"))
    fin.session.commit()
    now = fin.valuation(acct.id, MID)
    assert now is not None and (now.fair_market_value, now.encumbrance) == (
        D("1500.00"),
        D("10.00"),
    )


def test_database_enforces_resource_rules(fin: FinancialEvidence) -> None:
    (p,) = _people(fin.session, 1)
    res = fin.create_resource(ResourceType.CASH, D("50"), {p: D("1")}, SELF, START)
    fin.session.commit()
    base = {
        "resource_id": res.id,
        "resource_type": ResourceType.CASH,
        "fair_market_value": D("1"),
        "encumbrance": D("0"),
        "cash_surrender_value": None,
        "institution_name": None,
        "account_number_ciphertext": None,
        "account_last4": None,
        "attributes_type": None,
        "attributes_version": None,
        "attributes": {},
    }
    later = date(2030, 1, 1)
    _db_error(
        fin,
        "values_non_negative",
        lambda: fin.valuations.record(SELF, later, **{**base, "fair_market_value": D("-1")}),
    )
    _db_error(
        fin,
        "account_last4_with_number",
        lambda: fin.valuations.record(SELF, later, **{**base, "account_last4": "1234"}),
    )
    _db_error(
        fin,
        "ex_resource_valuation_one_per_resource",
        lambda: fin.valuations.record(SELF, MID, **base),
    )
    _db_error(
        fin,
        "ck_resource_ownership_share_range",
        lambda: fin.ownership.record(
            SELF, later, resource_id=res.id, person_id=p, ownership_share=D("0"), can_access=True
        ),
    )
    _db_error(
        fin,
        "ex_resource_ownership_one_per_owner",
        lambda: fin.ownership.record(
            SELF, MID, resource_id=res.id, person_id=p, ownership_share=D("0.1"), can_access=True
        ),
    )


# -- classification and logging ------------------------------------------------------------


def test_irs_sourced_facts_are_fti(fin: FinancialEvidence) -> None:
    (p,) = _people(fin.session, 1)
    reported = fin.record_income(p, IncomeType.WAGES, D("1"), Frequency.ANNUALLY, SELF, START)
    with fti_access():
        from_irs = fin.record_income(
            p, IncomeType.INTEREST, D("12"), Frequency.ANNUALLY, IRS, START
        )
    assert is_fti(from_irs) is True
    assert is_fti(reported) is False


def test_logs_carry_ids_only(fin: FinancialEvidence, monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[tuple[str, dict[str, Any]]] = []

    class Recorder:
        def info(self, event: str, **kw: Any) -> None:
            events.append((event, kw))

    monkeypatch.setattr(financial_module, "log", Recorder())
    (p,) = _people(fin.session, 1)
    income = fin.record_income(
        p,
        IncomeType.WAGES,
        D("987.65"),
        Frequency.WEEKLY,
        SELF,
        START,
        payer_name="Synthetic Payer",
    )
    savings = fin.create_resource(
        ResourceType.SAVINGS, D("4321.09"), {p: D("1")}, SELF, START, account_number=ACCOUNT
    )
    assert events == [
        ("income_recorded", {"fact_id": str(income.fact_id)}),
        ("resource_created", {"resource_id": str(savings.id)}),
    ]
