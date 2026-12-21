"""Financial evidence (#14): employment, income, expenses and resources.

Store gross, as-reported facts only. Whether and how anything is *counted* (MAGI vs SNAP vs
SSI-related methodology, monthly conversion, disregards, exclusions) is a rule, never a
column. Program-specific detail goes in ``attributes``, validated by the fact-type registry
when ``attributes_type`` is set.
"""

import uuid
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    ForeignKeyConstraint,
    Numeric,
    SmallInteger,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql.schema import SchemaItem

from app.db.base import Base, CreatedAtMixin, CreatedByMixin, UUIDPrimaryKeyMixin
from app.db.temporal import FTI_SCHEMA, EvidenceBase, EvidenceSource
from app.db.types import str_enum

MONEY = Numeric(12, 2)


class Frequency(StrEnum):
    HOURLY = "hourly"
    DAILY = "daily"
    WEEKLY = "weekly"
    BIWEEKLY = "biweekly"
    SEMIMONTHLY = "semimonthly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    SEMIANNUALLY = "semiannually"
    ANNUALLY = "annually"
    ONE_TIME = "one_time"


class IncomeType(StrEnum):
    WAGES = "wages"
    TIPS = "tips"
    SELF_EMPLOYMENT = "self_employment"
    SOCIAL_SECURITY = "social_security"  # RSDI (retirement, survivors, disability)
    SSI = "ssi"
    UNEMPLOYMENT = "unemployment"
    WORKERS_COMPENSATION = "workers_compensation"
    PENSION = "pension"
    RETIREMENT_DISTRIBUTION = "retirement_distribution"
    VETERANS_BENEFITS = "veterans_benefits"
    CHILD_SUPPORT_RECEIVED = "child_support_received"
    ALIMONY_RECEIVED = "alimony_received"
    INTEREST = "interest"
    DIVIDENDS = "dividends"
    CAPITAL_GAINS = "capital_gains"
    RENTAL = "rental"
    TANF = "tanf"
    IN_KIND = "in_kind"
    LUMP_SUM = "lump_sum"
    # Foster care or guardianship payments for someone the household cares for (``for_person_id``).
    FOSTER_CARE = "foster_care"
    OTHER = "other"


EARNED_INCOME_TYPES = frozenset({IncomeType.WAGES, IncomeType.TIPS, IncomeType.SELF_EMPLOYMENT})


class ExpenseType(StrEnum):
    RENT = "rent"
    MORTGAGE = "mortgage"
    PROPERTY_TAX = "property_tax"
    HOMEOWNERS_INSURANCE = "homeowners_insurance"
    CONDO_FEES = "condo_fees"
    HEATING_COOLING = "heating_cooling"
    ELECTRIC = "electric"
    WATER_SEWER = "water_sewer"
    TELEPHONE = "telephone"
    OTHER_UTILITY = "other_utility"
    DEPENDENT_CARE = "dependent_care"
    CHILD_SUPPORT_PAID = "child_support_paid"
    MEDICAL = "medical"
    HEALTH_INSURANCE_PREMIUM = "health_insurance_premium"
    ALIMONY_PAID = "alimony_paid"
    STUDENT_LOAN_INTEREST = "student_loan_interest"
    OTHER = "other"


SHELTER_EXPENSE_TYPES = frozenset(
    {
        ExpenseType.RENT,
        ExpenseType.MORTGAGE,
        ExpenseType.PROPERTY_TAX,
        ExpenseType.HOMEOWNERS_INSURANCE,
        ExpenseType.CONDO_FEES,
        ExpenseType.HEATING_COOLING,
        ExpenseType.ELECTRIC,
        ExpenseType.WATER_SEWER,
        ExpenseType.TELEPHONE,
        ExpenseType.OTHER_UTILITY,
    }
)
# Expenses paid on someone else's behalf name that person (care for a child, medical bills).
BENEFICIARY_EXPENSE_TYPES = frozenset({ExpenseType.DEPENDENT_CARE, ExpenseType.MEDICAL})


class ResourceType(StrEnum):
    CASH = "cash"
    CHECKING = "checking"
    SAVINGS = "savings"
    CERTIFICATE_OF_DEPOSIT = "certificate_of_deposit"
    STOCKS_BONDS = "stocks_bonds"
    RETIREMENT_ACCOUNT = "retirement_account"
    HOME = "home"
    OTHER_REAL_PROPERTY = "other_real_property"
    VEHICLE = "vehicle"
    LIFE_INSURANCE = "life_insurance"
    BURIAL_FUND = "burial_fund"
    BURIAL_SPACE = "burial_space"
    ANNUITY = "annuity"
    TRUST = "trust"
    OTHER = "other"


ACCOUNT_RESOURCE_TYPES = frozenset(
    {
        ResourceType.CHECKING,
        ResourceType.SAVINGS,
        ResourceType.CERTIFICATE_OF_DEPOSIT,
        ResourceType.STOCKS_BONDS,
        ResourceType.RETIREMENT_ACCOUNT,
        ResourceType.ANNUITY,
    }
)


def _person_fk(*, index: bool = True) -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("person.id"), index=index)


class AttributesMixin:
    """Program-specific JSONB detail, validated by a registered fact type when one is named."""

    attributes_type: Mapped[str | None] = mapped_column(String(50))
    attributes_version: Mapped[int | None] = mapped_column(SmallInteger)
    attributes: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )

    @classmethod
    def attributes_table_args(cls, table: str) -> tuple[SchemaItem, ...]:
        return (
            ForeignKeyConstraint(
                ["attributes_type", "attributes_version"],
                ["fact_type.code", "fact_type.version"],
                name=f"fk_{table}_attributes_fact_type",
            ),
            CheckConstraint(
                "jsonb_typeof(attributes) = 'object' AND ((attributes_type IS NULL) = "
                "(attributes_version IS NULL)) AND (attributes_type IS NOT NULL OR "
                "attributes = '{}'::jsonb)",
                name="attributes_typed",
            ),
        )


class Employment(AttributesMixin, EvidenceBase):
    """A job or self-employment. Earnings are separate ``income`` rows that reference it."""

    __tablename__ = "employment"

    person_id: Mapped[uuid.UUID] = _person_fk()
    employer_name: Mapped[str] = mapped_column(String(200))
    self_employed: Mapped[bool] = mapped_column(Boolean, default=False)
    hours_per_week: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    start_date: Mapped[date | None] = mapped_column(Date)

    @classmethod
    def extra_table_args(cls) -> tuple[SchemaItem, ...]:
        return (
            *cls.attributes_table_args("employment"),
            CheckConstraint("hours_per_week BETWEEN 0 AND 168", name="hours_range"),
        )


class IncomeColumns(AttributesMixin):
    """One stream of gross income at a frequency. ``amount`` is per period (per hour if hourly).

    Shared by ``Income`` and ``FtiIncome``: the same fact, stored apart when it is FTI."""

    person_id: Mapped[uuid.UUID] = _person_fk()
    income_type: Mapped[IncomeType] = mapped_column(str_enum(IncomeType))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    frequency: Mapped[Frequency] = mapped_column(str_enum(Frequency))
    hours_per_week: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    # Self-employment: gross receipts in ``amount``, allowable costs here, same frequency.
    business_expenses: Mapped[Decimal | None] = mapped_column(MONEY)
    # The employment lineage this income comes from (earned income only).
    employment_lineage_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    payer_name: Mapped[str | None] = mapped_column(String(200))
    # Whom a foster care or guardianship payment is for: who gets it is ``person_id``.
    for_person_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id")
    )

    @classmethod
    def income_table_args(cls, table: str) -> tuple[SchemaItem, ...]:
        return (
            *cls.attributes_table_args(table),
            CheckConstraint("amount >= 0", name="amount_non_negative"),
            CheckConstraint(
                "(frequency = 'hourly') = (hours_per_week IS NOT NULL)",
                name="hours_iff_hourly",
            ),
            CheckConstraint("hours_per_week BETWEEN 0 AND 168", name="hours_range"),
            CheckConstraint(
                "business_expenses IS NULL OR (income_type IN ('self_employment', 'rental') "
                "AND business_expenses >= 0)",
                name="business_expenses_income_types",
            ),
            CheckConstraint(
                "employment_lineage_id IS NULL OR income_type IN "
                "('wages', 'tips', 'self_employment')",
                name="employment_only_earned",
            ),
            CheckConstraint(
                "(income_type = 'foster_care') = (for_person_id IS NOT NULL)",
                name="for_person_iff_foster_care",
            ),
        )


class Income(IncomeColumns, EvidenceBase):
    """Income from any source except IRS data (which is FTI and lives in ``FtiIncome``)."""

    __tablename__ = "income"

    @classmethod
    def extra_table_args(cls) -> tuple[SchemaItem, ...]:
        return cls.income_table_args("income")


class FtiIncome(IncomeColumns, EvidenceBase):
    """Income from IRS data (federal tax information, IRS Pub 1075), segregated in the fti
    schema. Row-level security shows it only to contexts with ``fti_access``."""

    __tablename__ = "fti_income"
    __schema__ = FTI_SCHEMA
    audit_data_classes = frozenset({"pii", "fti"})

    @classmethod
    def extra_table_args(cls) -> tuple[SchemaItem, ...]:
        return (
            *cls.income_table_args("fti_income"),
            CheckConstraint(f"source = '{EvidenceSource.FDSH_IRS.value}'", name="only_fti"),
        )


class Expense(AttributesMixin, EvidenceBase):
    """An expense paid by ``person``; ``for_person_id`` when paid for someone else."""

    __tablename__ = "expense"

    person_id: Mapped[uuid.UUID] = _person_fk()
    expense_type: Mapped[ExpenseType] = mapped_column(str_enum(ExpenseType))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    frequency: Mapped[Frequency] = mapped_column(str_enum(Frequency))
    for_person_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id")
    )
    address_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("address.id")
    )

    @classmethod
    def extra_table_args(cls) -> tuple[SchemaItem, ...]:
        return (
            *cls.attributes_table_args("expense"),
            CheckConstraint("amount >= 0", name="amount_non_negative"),
            CheckConstraint("frequency <> 'hourly'", name="not_hourly"),
        )


class Resource(UUIDPrimaryKeyMixin, CreatedAtMixin, CreatedByMixin, Base):
    """Anchor for an asset. Its value over time and its owners are evidence rows."""

    __tablename__ = "resource"


class ResourceValuation(AttributesMixin, EvidenceBase):
    """What a resource is and is worth over time. Account numbers are stored encrypted."""

    __tablename__ = "resource_valuation"

    resource_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("resource.id"), index=True
    )
    resource_type: Mapped[ResourceType] = mapped_column(str_enum(ResourceType))
    fair_market_value: Mapped[Decimal] = mapped_column(MONEY)
    encumbrance: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    cash_surrender_value: Mapped[Decimal | None] = mapped_column(MONEY)
    institution_name: Mapped[str | None] = mapped_column(String(200))
    account_number_ciphertext: Mapped[str | None] = mapped_column(String(255))
    account_last4: Mapped[str | None] = mapped_column(String(4))

    @classmethod
    def extra_table_args(cls) -> tuple[SchemaItem, ...]:
        return (
            *cls.attributes_table_args("resource_valuation"),
            CheckConstraint(
                "fair_market_value >= 0 AND encumbrance >= 0 "
                "AND coalesce(cash_surrender_value, 0) >= 0",
                name="values_non_negative",
            ),
            CheckConstraint(
                "(account_number_ciphertext IS NULL) = (account_last4 IS NULL)",
                name="account_last4_with_number",
            ),
        )


class ResourceOwnership(EvidenceBase):
    """A person's share of a resource over time (joint ownership is common)."""

    __tablename__ = "resource_ownership"

    resource_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("resource.id"), index=True
    )
    person_id: Mapped[uuid.UUID] = _person_fk()
    ownership_share: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    # Whether this owner can legally access/liquidate the resource (e.g. joint accounts).
    can_access: Mapped[bool] = mapped_column(Boolean, default=True)

    @classmethod
    def extra_table_args(cls) -> tuple[SchemaItem, ...]:
        return (
            CheckConstraint("ownership_share > 0 AND ownership_share <= 1", name="share_range"),
        )
