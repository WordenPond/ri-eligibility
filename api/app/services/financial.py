"""Record and read financial evidence (#14). Callers own the transaction.

Validation here covers what a constraint cannot express (cross-row rules such as ownership
shares summing to at most 100%, or income tied to someone else's job). Counting rules
(what is income for MAGI vs SNAP, conversion to monthly amounts) belong to the rules engine.
"""

import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, context_or_none
from app.core.crypto import FieldCipher
from app.core.logging import get_logger
from app.db.temporal import EvidenceBase, EvidenceSource
from app.facts import REGISTRY, FactTypeRegistry
from app.models.financial import (
    ACCOUNT_RESOURCE_TYPES,
    BENEFICIARY_EXPENSE_TYPES,
    EARNED_INCOME_TYPES,
    SHELTER_EXPENSE_TYPES,
    Employment,
    Expense,
    ExpenseType,
    Frequency,
    FtiIncome,
    Income,
    IncomeType,
    Resource,
    ResourceOwnership,
    ResourceType,
    ResourceValuation,
)
from app.services.audit import classes_of, default_audit_log
from app.services.evidence import EvidenceRepository, Provenance

log = get_logger(__name__)

# Sources whose data is federal tax information (IRS Publication 1075).
FTI_SOURCES = frozenset({EvidenceSource.FDSH_IRS})
# Income kinds whose gross is counted after the cost of doing business: self-employment, and rent
# after the cost of earning it (7 CFR 273.9(b)(1)(ii), 273.11(a); RICR §1.5.4(A)(2)).
COSTS_OF_DOING_BUSINESS = frozenset({IncomeType.SELF_EMPLOYMENT, IncomeType.RENTAL})


class FinancialError(ValueError):
    """Input that can never be valid. Messages never include amounts or account numbers."""


@dataclass(frozen=True)
class OwnedResource:
    resource_id: uuid.UUID
    valuation: ResourceValuation
    ownership: ResourceOwnership


def _fti_access() -> bool:
    ctx = context_or_none()
    return ctx is not None and ctx.fti_access


def is_fti(row: EvidenceBase) -> bool:
    """Whether a fact came from IRS data and must be handled as FTI (Pub 1075)."""
    return row.source in FTI_SOURCES


def account_context(resource_id: uuid.UUID) -> str:
    return f"resource_valuation|{resource_id}|account_number"


def _non_negative(value: Decimal | None, label: str) -> None:
    if value is not None and value < 0:
        raise FinancialError(f"{label} cannot be negative")


class FinancialEvidence:
    def __init__(
        self,
        session: Session,
        cipher: FieldCipher | None = None,
        registry: FactTypeRegistry = REGISTRY,
    ) -> None:
        self.session = session
        self.cipher = cipher or FieldCipher()
        self.registry = registry
        self.employment = EvidenceRepository(session, Employment)
        self.income = EvidenceRepository(session, Income)
        # IRS-sourced income is FTI and lives apart in the fti schema (IRS Pub 1075).
        self.fti_income = EvidenceRepository(session, FtiIncome)
        self.expenses = EvidenceRepository(session, Expense)
        self.valuations = EvidenceRepository(session, ResourceValuation)
        self.ownership = EvidenceRepository(session, ResourceOwnership)

    def _attributes(self, typed: tuple[str, Mapping[str, Any]] | None) -> dict[str, Any]:
        if typed is None:
            return {"attributes_type": None, "attributes_version": None, "attributes": {}}
        code, data = typed
        ft, clean = self.registry.validate(code, dict(data))
        return {"attributes_type": ft.code, "attributes_version": ft.version, "attributes": clean}

    # -- employment and income ----------------------------------------------------------

    def record_employment(
        self,
        person_id: uuid.UUID,
        employer_name: str,
        provenance: Provenance,
        valid_from: date,
        valid_to: date | None = None,
        *,
        self_employed: bool = False,
        hours_per_week: Decimal | None = None,
        start_date: date | None = None,
        attributes: tuple[str, Mapping[str, Any]] | None = None,
    ) -> Employment:
        name = employer_name.strip()
        if not name:
            raise FinancialError("employer name is required")
        if hours_per_week is not None and not 0 <= hours_per_week <= 168:
            raise FinancialError("hours per week must be between 0 and 168")
        return self.employment.record(
            provenance,
            valid_from,
            valid_to,
            person_id=person_id,
            employer_name=name,
            self_employed=self_employed,
            hours_per_week=hours_per_week,
            start_date=start_date,
            **self._attributes(attributes),
        )

    def record_income(
        self,
        person_id: uuid.UUID,
        income_type: IncomeType,
        amount: Decimal,
        frequency: Frequency,
        provenance: Provenance,
        valid_from: date,
        valid_to: date | None = None,
        *,
        hours_per_week: Decimal | None = None,
        business_expenses: Decimal | None = None,
        employment: Employment | None = None,
        payer_name: str | None = None,
        for_person_id: uuid.UUID | None = None,
        attributes: tuple[str, Mapping[str, Any]] | None = None,
    ) -> Income | FtiIncome:
        """Record income; IRS-sourced income is FTI and is stored in ``fti.fti_income``, which
        needs a context with FTI access (row-level security enforces it too). ``for_person_id``:
        whom a foster care or guardianship payment is for, which it always says."""
        fti = provenance.source in FTI_SOURCES
        if fti and not _fti_access():
            raise FinancialError("recording IRS income needs federal tax information access")
        _non_negative(amount, "amount")
        _non_negative(business_expenses, "business expenses")
        if (frequency is Frequency.HOURLY) != (hours_per_week is not None):
            raise FinancialError("hours per week are required exactly for hourly income")
        if hours_per_week is not None and not 0 <= hours_per_week <= 168:
            raise FinancialError("hours per week must be between 0 and 168")
        if business_expenses is not None and income_type not in COSTS_OF_DOING_BUSINESS:
            raise FinancialError("business expenses apply only to self-employment or rental income")
        if (income_type is IncomeType.FOSTER_CARE) != (for_person_id is not None):
            raise FinancialError("a foster care payment, and only that, says whom it is for")
        if for_person_id == person_id:
            raise FinancialError("a foster care payment is for someone other than who gets it")
        if employment is not None:
            if income_type not in EARNED_INCOME_TYPES:
                raise FinancialError("only earned income can be linked to employment")
            if employment.person_id != person_id:
                raise FinancialError("income must be linked to the earner's own employment")
            if employment.self_employed != (income_type is IncomeType.SELF_EMPLOYMENT):
                raise FinancialError(
                    "self-employment income must link to self-employment, wages to a job"
                )
        repository: EvidenceRepository[Income] | EvidenceRepository[FtiIncome] = (
            self.fti_income if fti else self.income
        )
        row = repository.record(
            provenance,
            valid_from,
            valid_to,
            person_id=person_id,
            income_type=income_type,
            amount=amount,
            frequency=frequency,
            hours_per_week=hours_per_week,
            business_expenses=business_expenses,
            employment_lineage_id=employment.lineage_id if employment else None,
            payer_name=payer_name,
            for_person_id=for_person_id,
            **self._attributes(attributes),
        )
        log.info("income_recorded", fact_id=str(row.fact_id))
        return row

    def incomes_of(
        self, person_id: uuid.UUID, on: date, known_at: datetime | None = None
    ) -> list[Income | FtiIncome]:
        """Income in effect on ``on``. IRS-sourced income is included only when the current
        context may read federal tax information."""
        rows: list[Income | FtiIncome] = list(self.income.as_of(on, known_at, person_id=person_id))
        if _fti_access():
            rows.extend(self.fti_income.as_of(on, known_at, person_id=person_id))
        return rows

    def jobs_of(
        self, person_id: uuid.UUID, on: date, known_at: datetime | None = None
    ) -> list[Employment]:
        return self.employment.as_of(on, known_at, person_id=person_id)

    # -- expenses -----------------------------------------------------------------------

    def record_expense(
        self,
        person_id: uuid.UUID,
        expense_type: ExpenseType,
        amount: Decimal,
        frequency: Frequency,
        provenance: Provenance,
        valid_from: date,
        valid_to: date | None = None,
        *,
        for_person_id: uuid.UUID | None = None,
        address_id: uuid.UUID | None = None,
        attributes: tuple[str, Mapping[str, Any]] | None = None,
    ) -> Expense:
        _non_negative(amount, "amount")
        if frequency is Frequency.HOURLY:
            raise FinancialError("expenses cannot be hourly")
        if for_person_id is not None and expense_type not in BENEFICIARY_EXPENSE_TYPES:
            raise FinancialError("only dependent care and medical expenses name a beneficiary")
        if address_id is not None and expense_type not in SHELTER_EXPENSE_TYPES:
            raise FinancialError("only shelter and utility expenses name an address")
        return self.expenses.record(
            provenance,
            valid_from,
            valid_to,
            person_id=person_id,
            expense_type=expense_type,
            amount=amount,
            frequency=frequency,
            for_person_id=for_person_id,
            address_id=address_id,
            **self._attributes(attributes),
        )

    def expenses_paid_by(
        self, person_id: uuid.UUID, on: date, known_at: datetime | None = None
    ) -> list[Expense]:
        return self.expenses.as_of(on, known_at, person_id=person_id)

    # -- resources ----------------------------------------------------------------------

    def typed(self, code: str, data: Mapping[str, Any]) -> dict[str, Any]:
        """The attribute columns for ``data`` of the fact type ``code``, validated."""
        return self._attributes((code, data))

    def create_resource(
        self,
        resource_type: ResourceType,
        fair_market_value: Decimal,
        owners: Mapping[uuid.UUID, Decimal],
        provenance: Provenance,
        valid_from: date,
        *,
        encumbrance: Decimal = Decimal("0"),
        cash_surrender_value: Decimal | None = None,
        institution_name: str | None = None,
        account_number: str | None = None,
        attributes: tuple[str, Mapping[str, Any]] | None = None,
        access: Mapping[uuid.UUID, bool] | None = None,
    ) -> Resource:
        """``access``: whether each owner can get at it, if known. Otherwise everyone can."""
        for value, label in (
            (fair_market_value, "fair market value"),
            (encumbrance, "encumbrance"),
            (cash_surrender_value, "cash surrender value"),
        ):
            _non_negative(value, label)
        if not owners:
            raise FinancialError("a resource needs at least one owner")
        self._check_shares(owners.values())
        canonical: str | None = None
        if account_number is not None:
            if resource_type not in ACCOUNT_RESOURCE_TYPES:
                raise FinancialError("only financial accounts have account numbers")
            canonical = re.sub(r"[\s-]", "", account_number).upper()
            if not canonical.isalnum() or not 4 <= len(canonical) <= 34:
                raise FinancialError("account number must be 4 to 34 letters or digits")
        resource = Resource()
        self.session.add(resource)
        self.session.flush()
        ciphertext = (
            self.cipher.encrypt(canonical, account_context(resource.id)) if canonical else None
        )
        last4 = canonical[-4:] if canonical else None
        self.valuations.record(
            provenance,
            valid_from,
            resource_id=resource.id,
            resource_type=resource_type,
            fair_market_value=fair_market_value,
            encumbrance=encumbrance,
            cash_surrender_value=cash_surrender_value,
            institution_name=institution_name,
            account_number_ciphertext=ciphertext,
            account_last4=last4,
            **self._attributes(attributes),
        )
        for person_id, share in owners.items():
            self.ownership.record(
                provenance,
                valid_from,
                resource_id=resource.id,
                person_id=person_id,
                ownership_share=share,
                can_access=(access or {}).get(person_id, True),
            )
        log.info("resource_created", resource_id=str(resource.id))
        return resource

    @staticmethod
    def _check_shares(shares: Any) -> None:
        values = list(shares)
        if any(s <= 0 or s > 1 for s in values):
            raise FinancialError("each ownership share must be more than 0 and at most 1")
        if sum(values, Decimal("0")) > 1:
            raise FinancialError("ownership shares cannot add up to more than 100%")

    def valuation(
        self, resource_id: uuid.UUID, on: date, known_at: datetime | None = None
    ) -> ResourceValuation | None:
        rows = self.valuations.as_of(on, known_at, resource_id=resource_id)
        return rows[0] if rows else None

    def revalue(
        self,
        resource_id: uuid.UUID,
        effective: date,
        provenance: Provenance,
        *,
        fair_market_value: Decimal | None = None,
        encumbrance: Decimal | None = None,
        cash_surrender_value: Decimal | None = None,
    ) -> ResourceValuation:
        """The resource's value changed on ``effective`` (history before it is kept)."""
        current = self.valuation(resource_id, effective)
        if current is None:
            raise FinancialError("the resource has no valuation on that date")
        changes = {
            k: v
            for k, v in {
                "fair_market_value": fair_market_value,
                "encumbrance": encumbrance,
                "cash_surrender_value": cash_surrender_value,
            }.items()
            if v is not None
        }
        if not changes:
            raise FinancialError("nothing to change")
        for key, value in changes.items():
            _non_negative(value, key.replace("_", " "))
        return self.valuations.change(current.lineage_id, effective, provenance, **changes)

    def add_owner(
        self,
        resource_id: uuid.UUID,
        person_id: uuid.UUID,
        share: Decimal,
        provenance: Provenance,
        valid_from: date,
        *,
        can_access: bool = True,
    ) -> ResourceOwnership:
        existing = self.ownership.as_of(valid_from, resource_id=resource_id)
        self._check_shares([*(o.ownership_share for o in existing), share])
        return self.ownership.record(
            provenance,
            valid_from,
            resource_id=resource_id,
            person_id=person_id,
            ownership_share=share,
            can_access=can_access,
        )

    def resources_of(
        self, person_id: uuid.UUID, on: date, known_at: datetime | None = None
    ) -> list[OwnedResource]:
        owned = []
        for o in self.ownership.as_of(on, known_at, person_id=person_id):
            valuation = self.valuation(o.resource_id, on, known_at)
            if valuation is not None:
                owned.append(OwnedResource(o.resource_id, valuation, o))
        return owned

    def reveal_account_number(self, valuation: ResourceValuation) -> str | None:
        """Decrypt an account number: the only path to plaintext, and always audited."""
        if valuation.account_number_ciphertext is None:
            return None
        owners = self.session.scalars(
            select(ResourceOwnership.person_id)
            .where(ResourceOwnership.resource_id == valuation.resource_id)
            .distinct()
        ).all()
        default_audit_log().record(
            AuditAction.REVEAL,
            "resource_valuation",
            [valuation.id],
            subject_person_ids=owners,
            data_classes=classes_of(self.session, valuation),
            fields=["account_number"],
        )
        return self.cipher.decrypt(
            valuation.account_number_ciphertext, account_context(valuation.resource_id)
        )
