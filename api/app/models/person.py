"""Person identity (ADR 0005): a thin anchor plus effective-dated evidence about it.

``person`` holds no personal data. Names, demographics and identifiers are bitemporal
evidence rows because they change over time and need provenance and verification.
"""

import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import Boolean, Date, DateTime, Enum, ForeignKey, Index, Numeric, String, text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin
from app.db.temporal import EvidenceBase


def _enum[E: StrEnum](cls: type[E], length: int = 30) -> Enum:
    return Enum(
        cls,
        native_enum=False,
        length=length,
        validate_strings=True,
        values_callable=lambda e: [m.value for m in e],
    )


class PersonStatus(StrEnum):
    ACTIVE = "active"
    MERGED = "merged"  # duplicate record; see merged_into_person_id


class NameUse(StrEnum):
    LEGAL = "legal"
    PREFERRED = "preferred"
    ALIAS = "alias"
    MAIDEN = "maiden"


class SexAtBirth(StrEnum):
    FEMALE = "female"
    MALE = "male"
    UNKNOWN = "unknown"


class IdentifierType(StrEnum):
    SSN = "ssn"
    ITIN = "itin"
    MEDICARE_MBI = "medicare_mbi"
    MEDICAID_ID = "medicaid_id"
    ALIEN_NUMBER = "alien_number"
    I94_NUMBER = "i94_number"
    STATE_CLIENT_ID = "state_client_id"


class MatchMethod(StrEnum):
    DETERMINISTIC = "deterministic"
    PROBABILISTIC = "probabilistic"
    MANUAL = "manual"


class Person(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "person"

    status: Mapped[PersonStatus] = mapped_column(_enum(PersonStatus), default=PersonStatus.ACTIVE)
    merged_into_person_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id")
    )


class PersonName(EvidenceBase):
    __tablename__ = "person_name"

    person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("person.id"))
    name_use: Mapped[NameUse] = mapped_column(_enum(NameUse))
    given_name: Mapped[str] = mapped_column(String(100))
    middle_name: Mapped[str | None] = mapped_column(String(100))
    family_name: Mapped[str] = mapped_column(String(100))
    suffix: Mapped[str | None] = mapped_column(String(20))


class PersonDemographic(EvidenceBase):
    __tablename__ = "person_demographic"

    person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("person.id"))
    date_of_birth: Mapped[date] = mapped_column(Date)
    sex_at_birth: Mapped[SexAtBirth] = mapped_column(_enum(SexAtBirth))
    gender_identity: Mapped[str | None] = mapped_column(String(50))
    race: Mapped[list[str]] = mapped_column(ARRAY(String(50)), default=list)
    ethnicity: Mapped[list[str]] = mapped_column(ARRAY(String(50)), default=list)
    preferred_language: Mapped[str] = mapped_column(String(10), default="en")
    needs_interpreter: Mapped[bool] = mapped_column(Boolean, default=False)


class PersonIdentifier(EvidenceBase):
    """A government or program identifier. The value itself is only ever stored encrypted."""

    __tablename__ = "person_identifier"

    person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("person.id"))
    id_type: Mapped[IdentifierType] = mapped_column(_enum(IdentifierType))
    value_ciphertext: Mapped[str] = mapped_column(String(255))
    value_blind_index: Mapped[str] = mapped_column(String(64), index=True)
    last4: Mapped[str] = mapped_column(String(4))
    issuer: Mapped[str | None] = mapped_column(String(50))


class IdentityLink(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Links a record from a source (application, inbound feed, legacy system) to a Person.

    Unlinking sets ``unlinked_at`` rather than deleting, so the MPI's decisions are auditable
    and merges can be undone.
    """

    __tablename__ = "identity_link"
    __table_args__ = (
        Index(
            "uq_identity_link_active_source_record",
            "source_system",
            "source_record_id",
            unique=True,
            postgresql_where=text("unlinked_at IS NULL"),
        ),
    )

    source_system: Mapped[str] = mapped_column(String(50))
    source_record_id: Mapped[str] = mapped_column(String(100))
    person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("person.id"))
    match_method: Mapped[MatchMethod] = mapped_column(_enum(MatchMethod))
    match_score: Mapped[float | None] = mapped_column(Numeric(5, 4))
    unlinked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    unlink_reason: Mapped[str | None] = mapped_column(String(200))
