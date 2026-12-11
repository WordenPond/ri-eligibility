"""Fixture schema for synthetic personas and households.

These models describe *raw facts* about people (who they are, how they are related, where
they live, who buys and prepares food together, tax-filing expectations, income, resources,
coverage). They intentionally do NOT contain program households or eligibility results:
per ADR 0005, program units are derived by rules from these facts.

All data produced against this schema is synthetic. SSNs are restricted to ranges the SSA
never issues (area numbers 000, 666, 900-999), which the validator below enforces. For the
9xx area, the group must be 01-49 so values can never collide with IRS ITINs (9xx-50..99-xxxx).
"""

import re
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

_SYNTHETIC_SSN = re.compile(r"^((000|666)-\d{2}|9\d\d-(0[1-9]|[1-4]\d))-\d{4}$")


def is_synthetic_ssn(value: str) -> bool:
    """True only for SSNs in ranges SSA never issues (safe for public fixtures)."""
    return bool(_SYNTHETIC_SSN.match(value))


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Sex(StrEnum):
    FEMALE = "female"
    MALE = "male"


class RelationshipType(StrEnum):
    SPOUSE = "spouse"
    PARENT = "parent"  # from_person is the parent of to_person
    STEP_PARENT = "step_parent"
    SIBLING = "sibling"
    GRANDPARENT = "grandparent"
    UNRELATED = "unrelated"


class FilingStatus(StrEnum):
    SINGLE = "single"
    MARRIED_FILING_JOINTLY = "married_filing_jointly"
    MARRIED_FILING_SEPARATELY = "married_filing_separately"
    HEAD_OF_HOUSEHOLD = "head_of_household"


class IncomeType(StrEnum):
    WAGES = "wages"
    SELF_EMPLOYMENT_NET = "self_employment_net"
    SOCIAL_SECURITY_RETIREMENT = "social_security_retirement"
    SOCIAL_SECURITY_DISABILITY = "social_security_disability"
    SSI = "ssi"
    PENSION = "pension"
    UNEMPLOYMENT = "unemployment"
    CHILD_SUPPORT_RECEIVED = "child_support_received"


class Frequency(StrEnum):
    WEEKLY = "weekly"
    BIWEEKLY = "biweekly"
    SEMIMONTHLY = "semimonthly"
    MONTHLY = "monthly"
    ANNUAL = "annual"


class ResourceType(StrEnum):
    CHECKING = "checking"
    SAVINGS = "savings"
    HOME = "home"
    VEHICLE = "vehicle"
    RETIREMENT_ACCOUNT = "retirement_account"
    BURIAL_FUND = "burial_fund"
    LIFE_INSURANCE_CASH_VALUE = "life_insurance_cash_value"


class ExpenseType(StrEnum):
    RENT = "rent"
    MORTGAGE = "mortgage"
    PROPERTY_TAX = "property_tax"
    HEATING_COOLING = "heating_cooling"
    PHONE = "phone"
    DEPENDENT_CARE = "dependent_care"
    MEDICAL_OUT_OF_POCKET = "medical_out_of_pocket"
    CHILD_SUPPORT_PAID = "child_support_paid"


class ImmigrationStatus(StrEnum):
    US_CITIZEN = "us_citizen"
    LPR_5_PLUS_YEARS = "lpr_5_plus_years"
    LPR_UNDER_5_YEARS = "lpr_under_5_years"
    REFUGEE = "refugee"
    UNDOCUMENTED = "undocumented"


class LivingArrangement(StrEnum):
    COMMUNITY = "community"
    NURSING_FACILITY = "nursing_facility"


Money = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class Person(_Model):
    person_ref: str = Field(description="Fixture-local identifier, e.g. 'hh03-p1'")
    given_name: str
    family_name: str
    date_of_birth: date
    sex: Sex
    ssn: str | None = Field(default=None, description="Synthetic-range SSN only")
    immigration_status: ImmigrationStatus = ImmigrationStatus.US_CITIZEN
    pregnant: bool = False
    expected_children: int = Field(default=0, ge=0)
    disabled: bool = False
    blind: bool = False
    full_time_student: bool = False
    living_arrangement: LivingArrangement = LivingArrangement.COMMUNITY

    @field_validator("ssn")
    @classmethod
    def _ssn_must_be_synthetic(cls, v: str | None) -> str | None:
        if v is not None and not is_synthetic_ssn(v):
            raise ValueError(
                "fixtures may only use synthetic SSNs (area 000/666, or 9xx with group 01-49)"
            )
        return v


class Relationship(_Model):
    from_person: str
    to_person: str
    type: RelationshipType


class Address(_Model):
    line1: str
    city: str
    state: str = "RI"
    zip: str
    county: str


class TaxFilingExpectation(_Model):
    person_ref: str
    tax_year: int
    expects_to_file: bool
    filing_status: FilingStatus | None = None
    joint_filer: str | None = None
    claims_dependents: list[str] = Field(default_factory=list)
    expects_to_be_claimed_by: str | None = None


class Income(_Model):
    person_ref: str
    type: IncomeType
    amount: Money
    frequency: Frequency
    employer: str | None = None


class Expense(_Model):
    paid_by: str
    type: ExpenseType
    amount: Money
    frequency: Frequency


class Resource(_Model):
    owners: list[str]
    type: ResourceType
    value: Money


class MedicareEntitlement(_Model):
    person_ref: str
    part_a_start: date | None = None
    part_b_start: date | None = None
    part_d_enrolled: bool = False


class OtherCoverage(_Model):
    person_ref: str
    kind: str = Field(description="e.g. 'employer_sponsored', 'marketplace'")


class Household(_Model):
    """A synthetic dwelling and the raw facts about the people in it."""

    household_ref: str
    archetype: str
    description: str
    exercises: list[str] = Field(description="Rules/citations this scenario is meant to test")
    address: Address | None = Field(description="None for people experiencing homelessness")
    people: list[Person]
    relationships: list[Relationship] = Field(default_factory=list)
    meal_groups: list[list[str]] = Field(
        description="Groups of people who purchase and prepare food together (7 CFR 273.1)"
    )
    tax_filing: list[TaxFilingExpectation] = Field(default_factory=list)
    income: list[Income] = Field(default_factory=list)
    expenses: list[Expense] = Field(default_factory=list)
    resources: list[Resource] = Field(default_factory=list)
    medicare: list[MedicareEntitlement] = Field(default_factory=list)
    other_coverage: list[OtherCoverage] = Field(default_factory=list)


class FixtureSet(_Model):
    schema_version: str = "1"
    generator_seed: int
    reference_date: date
    notice: str = (
        "SYNTHETIC DATA. Any resemblance to real people is coincidental. "
        "SSNs are drawn from ranges SSA never issues."
    )
    households: list[Household]
