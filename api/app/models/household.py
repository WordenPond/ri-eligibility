"""The household graph (ADR 0005): relationships, residence, living/meal groups, tax facts.

These are the shared facts from which program units (MAGI household, SNAP household,
LTSS spousal pair) are *derived* by rules. Nothing here is a program household.
"""

import uuid
from enum import StrEnum

from sqlalchemy import Boolean, ForeignKey, SmallInteger, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, CreatedByMixin, UUIDPrimaryKeyMixin
from app.db.temporal import EvidenceBase
from app.db.types import str_enum


def _person_fk(*, index: bool = False) -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("person.id"), index=index)


# -- relationships ---------------------------------------------------------------------------


class RelationshipType(StrEnum):
    """Read as "<from person> is the <type> of <to person>"."""

    SPOUSE = "spouse"
    DOMESTIC_PARTNER = "domestic_partner"
    PARENT = "parent"
    CHILD = "child"
    STEP_PARENT = "step_parent"
    STEP_CHILD = "step_child"
    ADOPTIVE_PARENT = "adoptive_parent"
    ADOPTED_CHILD = "adopted_child"
    FOSTER_PARENT = "foster_parent"
    FOSTER_CHILD = "foster_child"
    SIBLING = "sibling"
    HALF_SIBLING = "half_sibling"
    STEP_SIBLING = "step_sibling"
    GRANDPARENT = "grandparent"
    GRANDCHILD = "grandchild"
    AUNT_UNCLE = "aunt_uncle"
    NIECE_NEPHEW = "niece_nephew"
    OTHER_RELATIVE = "other_relative"
    UNRELATED = "unrelated"
    # Legal/caretaking roles can coexist with a family relationship (e.g. grandparent who
    # is also legal guardian), so they are a separate category.
    LEGAL_GUARDIAN = "legal_guardian"
    WARD = "ward"
    CARETAKER_RELATIVE = "caretaker_relative"  # 42 CFR 435.4
    CARED_FOR_CHILD = "cared_for_child"


_PAIRS = [
    ("parent", "child"),
    ("step_parent", "step_child"),
    ("adoptive_parent", "adopted_child"),
    ("foster_parent", "foster_child"),
    ("grandparent", "grandchild"),
    ("aunt_uncle", "niece_nephew"),
    ("legal_guardian", "ward"),
    ("caretaker_relative", "cared_for_child"),
]
_SYMMETRIC = [
    "spouse",
    "domestic_partner",
    "sibling",
    "half_sibling",
    "step_sibling",
    "other_relative",
    "unrelated",
]

INVERSE: dict[RelationshipType, RelationshipType] = {
    **{RelationshipType(a): RelationshipType(b) for a, b in _PAIRS},
    **{RelationshipType(b): RelationshipType(a) for a, b in _PAIRS},
    **{RelationshipType(s): RelationshipType(s) for s in _SYMMETRIC},
}


class RelationshipCategory(StrEnum):
    FAMILY = "family"
    LEGAL = "legal"


LEGAL_TYPES = frozenset(
    {
        RelationshipType.LEGAL_GUARDIAN,
        RelationshipType.WARD,
        RelationshipType.CARETAKER_RELATIVE,
        RelationshipType.CARED_FOR_CHILD,
    }
)


def category_of(rel_type: RelationshipType) -> RelationshipCategory:
    return RelationshipCategory.LEGAL if rel_type in LEGAL_TYPES else RelationshipCategory.FAMILY


class Relationship(EvidenceBase):
    """A typed relationship between two people, stored once per pair and category.

    Rows are canonical: ``from_person_id < to_person_id``. Reading from the other side uses
    :data:`INVERSE`, so a pair can never hold contradictory inverse rows.
    """

    __tablename__ = "relationship"

    from_person_id: Mapped[uuid.UUID] = _person_fk(index=True)
    to_person_id: Mapped[uuid.UUID] = _person_fk(index=True)
    rel_type: Mapped[RelationshipType] = mapped_column(str_enum(RelationshipType))
    rel_category: Mapped[RelationshipCategory] = mapped_column(str_enum(RelationshipCategory))


# -- addresses and residence ---------------------------------------------------------------


class Address(UUIDPrimaryKeyMixin, CreatedAtMixin, CreatedByMixin, Base):
    """A normalized physical/mailing address, shared by everyone at it. Immutable."""

    __tablename__ = "address"

    line1: Mapped[str] = mapped_column(String(100))
    line2: Mapped[str | None] = mapped_column(String(100))
    city: Mapped[str] = mapped_column(String(60))
    state: Mapped[str] = mapped_column(String(2))
    zip5: Mapped[str] = mapped_column(String(5))
    zip4: Mapped[str | None] = mapped_column(String(4))
    county_fips: Mapped[str | None] = mapped_column(String(5))
    usps_validated: Mapped[bool] = mapped_column(Boolean, default=False)
    normalized_key: Mapped[str] = mapped_column(String(300), unique=True)


class ResidenceType(StrEnum):
    HOME = "home"
    MAILING = "mailing"
    TEMPORARY = "temporary"


class LivingArrangement(StrEnum):
    PRIVATE_RESIDENCE = "private_residence"
    NURSING_FACILITY = "nursing_facility"
    ICF_IID = "icf_iid"
    ASSISTED_LIVING = "assisted_living"
    GROUP_HOME = "group_home"
    HOSPITAL = "hospital"
    SHELTER = "shelter"
    HOMELESS = "homeless"
    INCARCERATED = "incarcerated"
    OTHER = "other"


class Residence(EvidenceBase):
    """Where a person lives or gets mail. Homeless residence may have no address."""

    __tablename__ = "residence"

    person_id: Mapped[uuid.UUID] = _person_fk()
    address_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("address.id"), index=True
    )
    residence_type: Mapped[ResidenceType] = mapped_column(str_enum(ResidenceType))
    living_arrangement: Mapped[LivingArrangement] = mapped_column(str_enum(LivingArrangement))


# -- living and meal groups ----------------------------------------------------------------


class LivingGroup(UUIDPrimaryKeyMixin, CreatedAtMixin, CreatedByMixin, Base):
    """People who live together, recorded explicitly because addresses are messy."""

    __tablename__ = "living_group"


class LivingGroupMember(EvidenceBase):
    __tablename__ = "living_group_member"

    living_group_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("living_group.id"), index=True
    )
    person_id: Mapped[uuid.UUID] = _person_fk()


class MealGroup(UUIDPrimaryKeyMixin, CreatedAtMixin, CreatedByMixin, Base):
    """People who customarily purchase food and prepare meals together (7 CFR 273.1(a))."""

    __tablename__ = "meal_group"


class MealGroupMember(EvidenceBase):
    __tablename__ = "meal_group_member"

    meal_group_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meal_group.id"), index=True
    )
    person_id: Mapped[uuid.UUID] = _person_fk()


class ParentalControl(EvidenceBase):
    """A child under 18 under the parental control of an adult who is not their parent.

    7 CFR 273.1(b)(1)(iii): such a child must be in the same SNAP household as that adult.
    """

    __tablename__ = "parental_control"

    child_person_id: Mapped[uuid.UUID] = _person_fk()
    controlling_person_id: Mapped[uuid.UUID] = _person_fk()


# -- tax facts (MAGI: 42 CFR 435.603(f)) ---------------------------------------------------


class FilingStatus(StrEnum):
    SINGLE = "single"
    MARRIED_FILING_JOINTLY = "married_filing_jointly"
    MARRIED_FILING_SEPARATELY = "married_filing_separately"
    HEAD_OF_HOUSEHOLD = "head_of_household"
    QUALIFYING_SURVIVING_SPOUSE = "qualifying_surviving_spouse"


class TaxFilingIntent(EvidenceBase):
    """Whether a person expects to file a federal return for a tax year, and how."""

    __tablename__ = "tax_filing_intent"

    person_id: Mapped[uuid.UUID] = _person_fk()
    tax_year: Mapped[int] = mapped_column(SmallInteger)
    expects_to_file: Mapped[bool] = mapped_column(Boolean)
    filing_status: Mapped[FilingStatus | None] = mapped_column(str_enum(FilingStatus))
    joint_filer_person_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id")
    )


class TaxDependentClaim(EvidenceBase):
    """``claimant`` expects to claim (or claimed) ``dependent`` for a tax year."""

    __tablename__ = "tax_dependent_claim"

    claimant_person_id: Mapped[uuid.UUID] = _person_fk(index=True)
    dependent_person_id: Mapped[uuid.UUID] = _person_fk()
    tax_year: Mapped[int] = mapped_column(SmallInteger)
    expected: Mapped[bool] = mapped_column(Boolean, default=True)
    claimed_on_last_return: Mapped[bool] = mapped_column(Boolean, default=False)
