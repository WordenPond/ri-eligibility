"""Status evidence (#15): immigration, disability, Medicare, other coverage, institutional stays.

As with financial evidence, store what was reported or verified, never a derived eligibility
flag. "Qualified non-citizen", "five-year bar met" or "disabled for SNAP" are rule outputs:
P.L. 119-21 §71109 (Medicaid, 10/1/2026) and §10108 (SNAP) changed them without changing a
single fact about anyone.
"""

import uuid
from datetime import date
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, SmallInteger, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql.schema import SchemaItem

from app.db.temporal import EvidenceBase
from app.db.types import str_enum
from app.models.financial import MONEY, AttributesMixin, Frequency


def _person_fk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("person.id"), index=True)


def _optional_person_fk() -> Mapped[uuid.UUID | None]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("person.id"))


class ImmigrationStatus(StrEnum):
    """USCIS/SAVE-level categories; which of them are eligible is a dated rule."""

    US_CITIZEN = "us_citizen"
    US_NATIONAL = "us_national"
    LAWFUL_PERMANENT_RESIDENT = "lawful_permanent_resident"
    REFUGEE = "refugee"
    ASYLEE = "asylee"
    WITHHOLDING_OF_REMOVAL = "withholding_of_removal"
    CUBAN_HAITIAN_ENTRANT = "cuban_haitian_entrant"
    COFA_MIGRANT = "cofa_migrant"
    PAROLEE = "parolee"
    CONDITIONAL_ENTRANT = "conditional_entrant"
    BATTERED_NONCITIZEN = "battered_noncitizen"
    TRAFFICKING_VICTIM = "trafficking_victim"
    AMERASIAN = "amerasian"
    SPECIAL_IMMIGRANT_VISA = "special_immigrant_visa"  # Iraqi/Afghan SIV
    AMERICAN_INDIAN_BORN_ABROAD = "american_indian_born_abroad"
    TEMPORARY_PROTECTED_STATUS = "temporary_protected_status"
    DEFERRED_ACTION = "deferred_action"
    NONIMMIGRANT = "nonimmigrant"
    OTHER_LAWFULLY_PRESENT = "other_lawfully_present"
    UNDOCUMENTED = "undocumented"


CITIZEN_STATUSES = frozenset({ImmigrationStatus.US_CITIZEN, ImmigrationStatus.US_NATIONAL})


class ImmigrationDocumentType(StrEnum):
    I_551 = "i_551"  # permanent resident card
    I_94 = "i_94"
    I_766 = "i_766"  # employment authorization
    I_327 = "i_327"
    I_571 = "i_571"
    I_20 = "i_20"
    DS_2019 = "ds_2019"
    FOREIGN_PASSPORT = "foreign_passport"
    NATURALIZATION_CERTIFICATE = "naturalization_certificate"
    CITIZENSHIP_CERTIFICATE = "citizenship_certificate"
    US_PASSPORT = "us_passport"
    BIRTH_CERTIFICATE = "birth_certificate"
    OTHER = "other"


class ImmigrationStatusFact(AttributesMixin, EvidenceBase):
    """A person's citizenship or immigration status over time (one at a time)."""

    __tablename__ = "immigration_status"

    person_id: Mapped[uuid.UUID] = _person_fk()
    status: Mapped[ImmigrationStatus] = mapped_column(str_enum(ImmigrationStatus))
    status_granted_on: Mapped[date | None] = mapped_column(Date)
    entry_date: Mapped[date | None] = mapped_column(Date)
    # For LPRs: the status held before adjustment (drives five-year-bar exemptions).
    prior_status: Mapped[ImmigrationStatus | None] = mapped_column(str_enum(ImmigrationStatus))
    document_type: Mapped[ImmigrationDocumentType | None] = mapped_column(
        str_enum(ImmigrationDocumentType)
    )
    document_number_ciphertext: Mapped[str | None] = mapped_column(String(255))
    document_expires_on: Mapped[date | None] = mapped_column(Date)
    save_case_number: Mapped[str | None] = mapped_column(String(20))
    # Facts that exempt people from bars or deeming; whether they apply is a rule.
    # None when nobody said: never a no (decision of 2026-12-28; 8 U.S.C. 1613(b)(2)).
    military_connection: Mapped[bool | None] = mapped_column(Boolean)
    qualifying_quarters: Mapped[int | None] = mapped_column(SmallInteger)
    sponsor_person_id: Mapped[uuid.UUID | None] = _optional_person_fk()

    @classmethod
    def extra_table_args(cls) -> tuple[SchemaItem, ...]:
        return (
            *cls.attributes_table_args("immigration_status"),
            CheckConstraint(
                "status NOT IN ('us_citizen', 'us_national') OR (prior_status IS NULL "
                "AND sponsor_person_id IS NULL AND save_case_number IS NULL)",
                name="citizen_has_no_noncitizen_detail",
            ),
            CheckConstraint(
                "prior_status IS NULL OR (status = 'lawful_permanent_resident' "
                "AND prior_status NOT IN ('us_citizen', 'us_national', "
                "'lawful_permanent_resident'))",
                name="prior_status_only_for_lpr",
            ),
            CheckConstraint(
                "document_type IS NOT NULL OR (document_number_ciphertext IS NULL "
                "AND document_expires_on IS NULL)",
                name="document_detail_needs_type",
            ),
            CheckConstraint("qualifying_quarters BETWEEN 0 AND 200", name="quarters_range"),
            CheckConstraint("sponsor_person_id <> person_id", name="not_own_sponsor"),
        )


class DisabilityType(StrEnum):
    DISABLED = "disabled"
    BLIND = "blind"


class DisabilitySource(StrEnum):
    SSA = "ssa"  # SSI/SSDI determination
    STATE_REVIEW_TEAM = "state_review_team"  # state disability determination
    RAILROAD_RETIREMENT_BOARD = "railroad_retirement_board"
    VETERANS_AFFAIRS = "veterans_affairs"
    PHYSICIAN_STATEMENT = "physician_statement"
    SELF_REPORTED = "self_reported"


class DisabilityFact(AttributesMixin, EvidenceBase):
    """A disability or blindness finding and who made it."""

    audit_data_classes = frozenset({"phi"})
    __tablename__ = "disability"

    person_id: Mapped[uuid.UUID] = _person_fk()
    disability_type: Mapped[DisabilityType] = mapped_column(str_enum(DisabilityType))
    determined_by: Mapped[DisabilitySource] = mapped_column(str_enum(DisabilitySource))
    onset_date: Mapped[date | None] = mapped_column(Date)
    determined_on: Mapped[date | None] = mapped_column(Date)
    next_review_on: Mapped[date | None] = mapped_column(Date)
    # VA ratings are a percentage, and some programs key on it.
    va_rating_percent: Mapped[int | None] = mapped_column(SmallInteger)

    @classmethod
    def extra_table_args(cls) -> tuple[SchemaItem, ...]:
        return (
            *cls.attributes_table_args("disability"),
            CheckConstraint(
                "determined_by <> 'self_reported' OR determined_on IS NULL",
                name="self_reported_not_determined",
            ),
            CheckConstraint(
                "onset_date IS NULL OR determined_on IS NULL OR onset_date <= determined_on",
                name="onset_before_determination",
            ),
            CheckConstraint(
                "determined_on IS NULL OR next_review_on IS NULL OR next_review_on > determined_on",
                name="review_after_determination",
            ),
            CheckConstraint(
                "va_rating_percent IS NULL OR (determined_by = 'veterans_affairs' "
                "AND va_rating_percent BETWEEN 0 AND 100 AND va_rating_percent % 10 = 0)",
                name="va_rating_only_from_va",
            ),
        )


class MedicarePart(StrEnum):
    A = "a"
    B = "b"
    C = "c"  # Medicare Advantage
    D = "d"


class MedicareEntitlement(AttributesMixin, EvidenceBase):
    """Entitlement to or enrollment in one Medicare part. ``valid_period`` is its dates.

    The MBI is a person identifier (``person_identifier``, type ``mbi``), not stored here.
    """

    audit_data_classes = frozenset({"phi"})
    __tablename__ = "medicare_entitlement"

    person_id: Mapped[uuid.UUID] = _person_fk()
    part: Mapped[MedicarePart] = mapped_column(str_enum(MedicarePart))
    # Part A only: premium-free (40 quarters) vs premium Part A.
    premium_free: Mapped[bool | None] = mapped_column(Boolean)
    # Part C/D: the plan's contract and plan ids, e.g. "H1234-001" / "S5678-002".
    plan_id: Mapped[str | None] = mapped_column(String(20))
    # The state pays the premium (buy-in), as reported on the MMA/buy-in files.
    state_buy_in: Mapped[bool] = mapped_column(Boolean, default=False)

    @classmethod
    def extra_table_args(cls) -> tuple[SchemaItem, ...]:
        return (
            *cls.attributes_table_args("medicare_entitlement"),
            CheckConstraint(
                "(part = 'a') = (premium_free IS NOT NULL)",
                name="premium_free_part_a",
            ),
            CheckConstraint("plan_id IS NULL OR part IN ('c', 'd')", name="plan_only_for_c_and_d"),
            CheckConstraint(
                "NOT state_buy_in OR part IN ('a', 'b')", name="buy_in_only_for_a_and_b"
            ),
        )


class CoverageType(StrEnum):
    EMPLOYER = "employer"
    COBRA = "cobra"
    RETIREE = "retiree"
    INDIVIDUAL_MARKET = "individual_market"
    MARKETPLACE = "marketplace"
    MEDICARE_SUPPLEMENT = "medicare_supplement"
    TRICARE = "tricare"
    VA_HEALTH_CARE = "va_health_care"
    PEACE_CORPS = "peace_corps"
    STUDENT_HEALTH_PLAN = "student_health_plan"
    LONG_TERM_CARE = "long_term_care"
    DENTAL_VISION_ONLY = "dental_vision_only"
    OTHER = "other"


EMPLOYMENT_COVERAGE_TYPES = frozenset(
    {CoverageType.EMPLOYER, CoverageType.COBRA, CoverageType.RETIREE}
)


class OtherCoverage(AttributesMixin, EvidenceBase):
    """Health coverage other than Medicaid/Medicare: third-party liability and MEC checks."""

    audit_data_classes = frozenset({"phi"})
    __tablename__ = "other_coverage"

    person_id: Mapped[uuid.UUID] = _person_fk()
    coverage_type: Mapped[CoverageType] = mapped_column(str_enum(CoverageType))
    carrier_name: Mapped[str] = mapped_column(String(200))
    policy_holder_person_id: Mapped[uuid.UUID | None] = _optional_person_fk()
    employer_name: Mapped[str | None] = mapped_column(String(200))
    policy_number_ciphertext: Mapped[str | None] = mapped_column(String(255))
    policy_last4: Mapped[str | None] = mapped_column(String(4))
    # The employee's share of the premium, as reported (affordability is a rule).
    employee_premium: Mapped[Decimal | None] = mapped_column(MONEY)
    premium_frequency: Mapped[Frequency | None] = mapped_column(str_enum(Frequency))

    @classmethod
    def extra_table_args(cls) -> tuple[SchemaItem, ...]:
        return (
            *cls.attributes_table_args("other_coverage"),
            CheckConstraint(
                "employer_name IS NULL OR coverage_type IN ('employer', 'cobra', 'retiree')",
                name="employer_only_for_job_coverage",
            ),
            CheckConstraint(
                "(employee_premium IS NULL) = (premium_frequency IS NULL) "
                "AND coalesce(employee_premium, 0) >= 0 "
                "AND coalesce(premium_frequency, 'monthly') <> 'hourly'",
                name="premium_with_frequency",
            ),
            CheckConstraint(
                "(policy_number_ciphertext IS NULL) = (policy_last4 IS NULL)",
                name="policy_last4_with_number",
            ),
        )


class FacilityType(StrEnum):
    NURSING_FACILITY = "nursing_facility"
    ICF_IID = "icf_iid"
    HOSPITAL = "hospital"
    PSYCHIATRIC_HOSPITAL = "psychiatric_hospital"  # IMD
    REHABILITATION = "rehabilitation"
    HOSPICE = "hospice"
    ASSISTED_LIVING = "assisted_living"
    SUBSTANCE_USE_TREATMENT = "substance_use_treatment"
    CORRECTIONAL = "correctional"
    OTHER = "other"


class InstitutionalStay(AttributesMixin, EvidenceBase):
    """A stay in a facility. ``valid_period`` runs from admission to discharge.

    Residence (``residence.living_arrangement``) says where someone lives; a stay records
    the episode that LTSS, inmate-exclusion and SNAP institution rules look at.
    """

    __tablename__ = "institutional_stay"

    person_id: Mapped[uuid.UUID] = _person_fk()
    facility_type: Mapped[FacilityType] = mapped_column(str_enum(FacilityType))
    facility_name: Mapped[str] = mapped_column(String(200))
    facility_npi: Mapped[str | None] = mapped_column(String(10))
    # Correctional stays: whether the person is held pending disposition of charges.
    pending_disposition: Mapped[bool | None] = mapped_column(Boolean)
    expected_discharge_on: Mapped[date | None] = mapped_column(Date)

    @classmethod
    def extra_table_args(cls) -> tuple[SchemaItem, ...]:
        return (
            *cls.attributes_table_args("institutional_stay"),
            CheckConstraint("facility_npi ~ '^[0-9]{10}$'", name="npi_format"),
            CheckConstraint(
                "(facility_type = 'correctional') = (pending_disposition IS NOT NULL)",
                name="pending_disposition_only_correctional",
            ),
        )
