"""The work queue's index (ADR 0013): docs/architecture/work-queue.md.

Neither table is a record of anything. ``work_item`` says which things *may* be waiting, never why,
and the live rules have the last word on each. ``work_mark`` says whose records changed, so that
those are looked at again. Both can be thrown away and made again from the records.
"""

import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.db.types import str_enum
from app.rules import Program


class WorkQueue(StrEnum):
    TO_DECIDE = "to_decide"
    NOTICE = "notice"
    CHANGE = "change"
    RENEWAL = "renewal"
    RESTORATION = "restoration"
    REMINDER = "reminder"
    HEARING = "hearing"


# What tells one item of a queue from another, besides the queue.
IDENTITY = (
    "queue",
    "application_id",
    "determination_id",
    "case_id",
    "hearing_request_id",
    "month",
)
# An item without what its queue lists could never be worked out again.
NAMES_ITS_SUBJECT = """CASE queue
  WHEN 'to_decide' THEN application_id IS NOT NULL
  WHEN 'notice' THEN application_id IS NOT NULL AND determination_id IS NOT NULL
  WHEN 'change' THEN application_id IS NOT NULL AND determination_id IS NOT NULL
  WHEN 'renewal' THEN case_id IS NOT NULL
  WHEN 'restoration' THEN application_id IS NOT NULL AND month IS NOT NULL
  WHEN 'reminder' THEN application_id IS NOT NULL AND case_id IS NOT NULL
  WHEN 'hearing' THEN application_id IS NOT NULL AND hearing_request_id IS NOT NULL
  ELSE false END"""
OPEN = text("closed_at IS NULL")


def _to(table: str) -> Mapped[uuid.UUID | None]:
    return mapped_column(UUID(as_uuid=True), ForeignKey(f"{table}.id"))


class WorkItem(UUIDPrimaryKeyMixin, Base):
    """Something that may be waiting for a worker. It holds ids and dates: no name, no reason, no
    amount, and nothing about federal tax information. Nothing in it depends on today: it holds
    the day it is to be shown from, not that it is due."""

    __tablename__ = "work_item"
    __table_args__ = (
        CheckConstraint(NAMES_ITS_SUBJECT, name="names_its_subject"),
        CheckConstraint("closed_at >= opened_at", name="closed_after_opened"),
        CheckConstraint("show_until >= show_from", name="shown_in_order"),
        # One open item for one thing, however many refresh it at once.
        Index(
            "uq_work_item_open",
            *IDENTITY,
            unique=True,
            postgresql_where=OPEN,
            postgresql_nulls_not_distinct=True,
        ),
        # A page of one queue, and a household's work together.
        Index("ix_work_item_open_queue", "queue", "sort_at", "id", postgresql_where=OPEN),
        Index("ix_work_item_open_applicant", "applicant_person_id", postgresql_where=OPEN),
        # What a mark about an application, or about a person, has to look at again.
        Index("ix_work_item_open_application", "application_id", postgresql_where=OPEN),
        Index("ix_work_item_open_person", "person_id", postgresql_where=OPEN),
    )

    queue: Mapped[WorkQueue] = mapped_column(str_enum(WorkQueue, 20))
    program: Mapped[Program] = mapped_column(str_enum(Program, 30))
    # Which worker's page shows it; none when that can't be told.
    kind: Mapped[str | None] = mapped_column(String(10))
    # Who applied: a household's work is grouped, and assigned, by them.
    applicant_person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id")
    )
    person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("person.id"))
    application_id: Mapped[uuid.UUID | None] = _to("application")
    determination_id: Mapped[uuid.UUID | None] = _to("determination")
    case_id: Mapped[uuid.UUID | None] = _to("eligibility_case")
    hearing_request_id: Mapped[uuid.UUID | None] = _to("hearing_request")
    month: Mapped[date | None] = mapped_column(Date)
    sort_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    show_from: Mapped[date | None] = mapped_column(Date)
    show_until: Mapped[date | None] = mapped_column(Date)  # the last day it is shown
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WorkMark(Base):
    """That something about a person or an application changed, and has to be looked at again.

    Written only by the database (``rie_mark_work``), once for each subject in a transaction. It
    says nothing of what changed. No foreign keys: a mark is no record, and checking them would
    slow down every write."""

    __tablename__ = "work_mark"
    __table_args__ = (
        CheckConstraint("num_nonnulls(person_id, application_id) = 1", name="one_subject"),
        # One transaction never waits for another here: ``xid`` differs. Transaction numbers
        # start again when a backup is restored elsewhere, so its start time is part of it too: a
        # new mark is never taken for an old one.
        Index(
            "uq_work_mark_subject",
            "xid",
            "marked_at",
            "person_id",
            "application_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
        Index("ix_work_mark_waiting", "id", postgresql_where=text("done_at IS NULL")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    person_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    application_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    xid: Mapped[int] = mapped_column(BigInteger)  # the transaction that made the change
    marked_at: Mapped[datetime] = mapped_column(  # when that transaction began
        DateTime(timezone=True), server_default=func.now()
    )
    # Set, never deleted, once the items are worked out again. An id alone couldn't tell: a
    # lower one can be committed after a higher one was dealt with.
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
