"""Fair hearings and appeals (#47): docs/architecture/appeals.md.

A household's request for a fair hearing on a SNAP, MSP, EAD, LTSS or MAGI decision, and what
follows it. Three append-only tables, following the ``determination``/``notice_delivery`` pattern
(#23, #130): one immutable intake fact, and events layered on top, read by "latest." Nothing here
mutates a ``Determination`` or an ``EligibilitySegment``; a reversal or modification points to the
application and month a worker redecides through the ordinary determine/grant pipeline, never by
editing what stands today.

``hearing_request`` always names the ``determination_id`` being appealed, resolved by the worker
who takes the request, the same way ``NoticeDelivery`` always points to one.
"""

import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.db.types import str_enum
from app.rules import Program


class HearingChannel(StrEnum):
    """How the household asked for a hearing."""

    IN_PERSON = "in_person"
    BY_MAIL = "by_mail"
    PHONE = "phone"
    ONLINE = "online"


class HearingOutcome(StrEnum):
    """What a hearing officer decided."""

    UPHELD = "upheld"
    REVERSED = "reversed"
    MODIFIED = "modified"
    WITHDRAWN = "withdrawn"
    DISMISSED = "dismissed"
    # Dismissed because the household did not appear, without good cause (42 CFR 431.223(b); 7 CFR
    # 273.15(j)(1)(ii)). FNS-366B counts these with withdrawn requests (#367).
    NO_SHOW = "no_show"


class HearingRequest(UUIDPrimaryKeyMixin, Base):
    """A household's request for a fair hearing on one determination (#47). Insert-only: a
    request is never changed, only superseded by a withdrawal (``HearingDecision`` with
    ``WITHDRAWN``) or decided."""

    __tablename__ = "hearing_request"
    # A request names who is appealing and often why, which can touch disability or income facts.
    audit_data_classes = frozenset({"pii", "phi"})

    program: Mapped[Program] = mapped_column(str_enum(Program, 30))
    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id"), index=True
    )
    other_person_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), default=list, server_default=text("'{}'")
    )
    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("application.id"), index=True
    )
    determination_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("determination.id"), index=True
    )
    requested_on: Mapped[date] = mapped_column(Date)
    channel: Mapped[HearingChannel] = mapped_column(str_enum(HearingChannel, 20))
    reason: Mapped[str | None] = mapped_column(Text)
    # Medicaid: continues by default unless declined (42 CFR 431.230 is read as automatic for a
    # timely request). SNAP tracks the same column, elected by the household at intake
    # (research 03 §4.6, §8.2's "continued-benefits flag").
    continued_benefits_elected: Mapped[bool] = mapped_column(Boolean, default=True)
    expedited: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str] = mapped_column(String(200))  # actor id, never a name


class HearingSchedule(UUIDPrimaryKeyMixin, Base):
    """When a hearing (or, for SNAP, an optional preceding Adjustment Conference) is set for.
    Insert-only; a later row for the same request supersedes an earlier one (rescheduling), read
    by latest ``created_at``."""

    __tablename__ = "hearing_schedule"
    audit_data_classes = frozenset({"pii", "phi"})

    hearing_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("hearing_request.id"), index=True
    )
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    adjustment_conference: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    location: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str] = mapped_column(String(200))


class HearingDecision(UUIDPrimaryKeyMixin, Base):
    """A hearing officer's decision on one request (#47). Insert-only, and at most one per
    request (``uq_hearing_decision_request``): a hearing is decided once. A reversal or
    modification never rewrites the appealed determination or its segments; it only points to the
    application and month a worker redecides, the same way a renewal links to the existing decide
    page (``docs/architecture/task-queues.md``)."""

    __tablename__ = "hearing_decision"
    audit_data_classes = frozenset({"pii", "phi"})
    __table_args__ = (UniqueConstraint("hearing_request_id", name="uq_hearing_decision_request"),)

    hearing_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("hearing_request.id"), index=True
    )
    outcome: Mapped[HearingOutcome] = mapped_column(str_enum(HearingOutcome, 20))
    decided_on: Mapped[date] = mapped_column(Date)
    rationale: Mapped[str | None] = mapped_column(Text)
    # Set when outcome is REVERSED or MODIFIED: the application and month a worker redecides.
    redecide_application_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("application.id")
    )
    redecide_month: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str] = mapped_column(String(200))


__all__ = [
    "HearingChannel",
    "HearingDecision",
    "HearingOutcome",
    "HearingRequest",
    "HearingSchedule",
]
