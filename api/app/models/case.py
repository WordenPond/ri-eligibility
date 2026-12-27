"""Continuity across renewals, nothing else (#45, ADR 0008): docs/adr/0008-case-continuity.md.

A case does not own a determination, a segment, a notice or an appeal; those keep the keys they
already have. It only links a later filing to the coverage it continues, and caches when the next
renewal is due so a worklist can watch it without re-deriving it from the latest determination.
"""

import uuid
from datetime import date
from enum import StrEnum

from sqlalchemy import Date, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin
from app.db.types import str_enum
from app.rules import Program


class CaseStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class Case(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """One person's continuing eligibility for one program, across however many filings. Opened
    the first time a filing for that person and program passes; each program's own service opens
    or reuses it, since not every program grants eligibility the same way (SNAP grants
    through ``SnapChanges``, Medicaid through ``SsiEligibility``).

    The table is ``eligibility_case``, not ``case``: the latter is a reserved SQL keyword."""

    __tablename__ = "eligibility_case"

    program: Mapped[Program] = mapped_column(str_enum(Program, 30))
    case_head_person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id"), index=True
    )
    opened_from_application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("application.id")
    )
    # Recomputed from the latest determination's own renewal date; never a second source of
    # truth. If this and the determination ever disagree, the determination wins.
    renewal_due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[CaseStatus] = mapped_column(str_enum(CaseStatus))
    created_by: Mapped[str] = mapped_column(String(200))  # actor id, never a name


class ApplicationCase(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Which case a filing continues, for one person on it (#45, ADR 0008). One row per person
    per application that continues something: an application with several applying people (MSP,
    EAD, LTSS) can continue a different case for each. Insert-only, and set once: a person's link
    for an application never changes once ``CaseService.continue_or_open`` has recorded it."""

    __tablename__ = "application_case"
    __table_args__ = (
        UniqueConstraint(
            "application_id", "person_id", name="uq_application_case_application_person"
        ),
    )

    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("application.id"), index=True
    )
    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id"), index=True
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("eligibility_case.id"), index=True
    )
    created_by: Mapped[str] = mapped_column(String(200))  # actor id, never a name
