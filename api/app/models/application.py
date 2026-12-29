"""Applications for benefits (#112): who applied together, for which program, and when.

An application is a filing record, not evidence. It holds identifiers, dates and a status; the
facts people reported are bitemporal evidence about each person, recorded in the same
transaction. Reading the evidence as known at ``application.created_at`` therefore gives exactly
what was reported, whatever is corrected later.
"""

import uuid
from datetime import date
from enum import StrEnum

from sqlalchemy import CheckConstraint, Date, ForeignKey, SmallInteger, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin
from app.db.types import str_enum
from app.rules import Program


class ApplicationStatus(StrEnum):
    SUBMITTED = "submitted"


class ApplicationFiling(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """One filing that opened applications for several programs (#42): who filed it and when. The
    household's facts were recorded once, in the same transaction as its applications."""

    __tablename__ = "application_filing"
    __table_args__ = (
        UniqueConstraint("submission_key", name="uq_application_filing_submission_key"),
    )

    application_date: Mapped[date] = mapped_column(Date)
    applicant_person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id"), index=True
    )
    created_by: Mapped[str] = mapped_column(String(200))  # actor id, never a name
    # As for an application: the key of one draft, and a hash of what it submitted.
    submission_key: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    content_hash: Mapped[str | None] = mapped_column(String(64))


class Application(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """``created_at`` is the recorded time of every fact reported on the application."""

    __tablename__ = "application"
    __table_args__ = (
        # A retried submission carries the same key; the unique index lets the database, not the
        # application, keep two attempts from both being recorded (#127). Many rows may have no
        # key (NULLs are distinct in a unique index).
        UniqueConstraint("submission_key", name="uq_application_submission_key"),
        CheckConstraint(
            "kind IS NULL OR (kind IN ('ead', 'ltss') AND program = 'non_magi_medicaid')",
            name="kind",
        ),
    )

    program: Mapped[Program] = mapped_column(str_enum(Program, 30))
    # ``ead`` or ``ltss``, which share a program; empty for the others, and for those filed before
    # it was kept, which are told apart by their applicant's answers.
    kind: Mapped[str | None] = mapped_column(String(10))
    application_date: Mapped[date] = mapped_column(Date)
    applicant_person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id"), index=True
    )
    status: Mapped[ApplicationStatus] = mapped_column(str_enum(ApplicationStatus))
    # Actor id, never a name. Indexed: an assister sees the people on what they filed (#20).
    created_by: Mapped[str] = mapped_column(String(200), index=True)
    # The client's random key for one draft, and a hash of what it submitted. The key says nothing
    # about anyone; neither it nor the body is ever logged.
    submission_key: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    # The filing for several programs that opened it (#42); none when filed on its own.
    filing_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("application_filing.id"), index=True
    )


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


class SnapJoined(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A report that someone joined the household after the application was filed (#182).

    A filing record like the application: who joined, from when, and when it was reported, and
    nothing else. What is true of them is evidence, dated from ``since``. Someone who leaves is
    recorded there as well (living and eating together end), and is never taken off a list."""

    __tablename__ = "snap_joined"
    __table_args__ = (
        UniqueConstraint("application_id", "person_id", name="uq_snap_joined_person"),
    )

    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("application.id"), index=True
    )
    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id"), index=True
    )
    since: Mapped[date] = mapped_column(Date)  # the day they joined
    # The time limit of 7 CFR 273.12(c)(1)(ii) runs from the report.
    reported_on: Mapped[date] = mapped_column(Date)
    created_by: Mapped[str] = mapped_column(String(200))  # actor id, never a name
