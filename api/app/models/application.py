"""Applications for benefits (#112): who applied together, for which program, and when.

An application is a filing record, not evidence. It holds identifiers, dates and a status; the
facts people reported are bitemporal evidence about each person, recorded in the same
transaction. Reading the evidence as known at ``application.created_at`` therefore gives exactly
what was reported, whatever is corrected later.
"""

import uuid
from datetime import date
from enum import StrEnum

from sqlalchemy import Date, ForeignKey, SmallInteger, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin
from app.db.types import str_enum
from app.rules import Program


class ApplicationStatus(StrEnum):
    SUBMITTED = "submitted"


class Application(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """``created_at`` is the recorded time of every fact reported on the application."""

    __tablename__ = "application"
    __table_args__ = (
        # A retried submission carries the same key; the unique index lets the database, not the
        # application, keep two attempts from both being recorded (#127). Many rows may have no
        # key (NULLs are distinct in a unique index).
        UniqueConstraint("submission_key", name="uq_application_submission_key"),
    )

    program: Mapped[Program] = mapped_column(str_enum(Program, 30))
    application_date: Mapped[date] = mapped_column(Date)
    applicant_person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id"), index=True
    )
    status: Mapped[ApplicationStatus] = mapped_column(str_enum(ApplicationStatus))
    created_by: Mapped[str] = mapped_column(String(200))  # actor id, never a name
    # The client's random key for one draft, and a hash of what it submitted. The key says nothing
    # about anyone; neither it nor the body is ever logged.
    submission_key: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    content_hash: Mapped[str | None] = mapped_column(String(64))


class ApplicationPerson(UUIDPrimaryKeyMixin, Base):
    """A person listed on an application. Not a household: program units are derived."""

    __tablename__ = "application_person"
    __table_args__ = (
        UniqueConstraint("application_id", "person_id", name="uq_application_person_person"),
        UniqueConstraint("application_id", "ref", name="uq_application_person_ref"),
        UniqueConstraint("application_id", "position", name="uq_application_person_position"),
    )

    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("application.id")
    )
    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id"), index=True
    )
    ref: Mapped[str] = mapped_column(String(64))  # the client's name for the person in the request
    position: Mapped[int] = mapped_column(SmallInteger)  # order listed, from 0
