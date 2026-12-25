"""Fair hearings and appeals (#47): docs/architecture/appeals.md.

A household's request for a fair hearing on a SNAP, MSP, EAD, LTSS or MAGI decision, and what
follows it. Append-only tables, following the ``determination``/``notice_delivery`` pattern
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
    Integer,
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
from app.models.notices import DeliveryMethod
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


class HearingNoticeKind(StrEnum):
    """What a notice about a hearing says."""

    SCHEDULED = "scheduled"  # when and where it is
    DECISION = "decision"  # how it ended: decided, withdrawn or dismissed


class ReopeningReason(StrEnum):
    """Why a hearing that was over goes on."""

    # A SNAP household that withdrew by word of mouth asked for it back (7 CFR 273.15(j)(2)).
    REINSTATED = "reinstated"
    # The household had good cause for not appearing, so the dismissal is vacated
    # (210-RICR-10-05-2 section 2.3.1(E)(3), (4)).
    GOOD_CAUSE = "good_cause"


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
    # The household asked for less notice than the law gives it, to have the hearing sooner (SNAP:
    # 7 CFR 273.15(l)).
    less_notice: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str] = mapped_column(String(200))


class HearingDecision(UUIDPrimaryKeyMixin, Base):
    """A hearing officer's decision on one request (#47). Insert-only. A hearing is
    decided once, unless it was reopened since (``HearingReopening``): ``round`` counts from 1, and
    there is at most one decision a round (``uq_hearing_decision_round``). A reversal or
    modification never rewrites the appealed determination or its segments; it only points to the
    application and month a worker redecides, the same way a renewal links to the existing decide
    page (``docs/architecture/task-queues.md``)."""

    __tablename__ = "hearing_decision"
    audit_data_classes = frozenset({"pii", "phi"})
    __table_args__ = (
        UniqueConstraint("hearing_request_id", "round", name="uq_hearing_decision_round"),
    )

    hearing_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("hearing_request.id"), index=True
    )
    round: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    outcome: Mapped[HearingOutcome] = mapped_column(str_enum(HearingOutcome, 20))
    decided_on: Mapped[date] = mapped_column(Date)
    rationale: Mapped[str | None] = mapped_column(Text)
    # Set when outcome is REVERSED or MODIFIED: the application and month a worker redecides.
    redecide_application_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("application.id")
    )
    redecide_month: Mapped[date | None] = mapped_column(Date)
    # For a withdrawal: whether by word of mouth, which a SNAP household can take back.
    withdrawn_orally: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str] = mapped_column(String(200))


class HearingDecisionText(UUIDPrimaryKeyMixin, Base):
    """What the hearing officer wrote about a decision, in one language (42 CFR 431.244(d), (e);
    7 CFR 273.15(q)(2); R.I. Gen. Laws 42-35-12). Insert-only: the latest in a language counts,
    and none is added in a language once the household was given the notice in it. A dismissal has
    only its reasons (``conclusions``)."""

    __tablename__ = "hearing_decision_text"
    audit_data_classes = frozenset({"pii", "phi"})

    hearing_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("hearing_request.id"), index=True
    )
    hearing_decision_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("hearing_decision.id"), index=True
    )
    language: Mapped[str] = mapped_column(String(5))
    facts: Mapped[str | None] = mapped_column(Text)
    conclusions: Mapped[str] = mapped_column(Text)
    evidence: Mapped[str | None] = mapped_column(Text)
    regulations: Mapped[str | None] = mapped_column(Text)
    effect: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str] = mapped_column(String(200))


class HearingReopening(UUIDPrimaryKeyMixin, Base):
    """A hearing that was withdrawn or dismissed goes on. Insert-only, at most one a decision: the
    decision it names no longer stands."""

    __tablename__ = "hearing_reopening"
    audit_data_classes = frozenset({"pii", "phi"})
    __table_args__ = (
        UniqueConstraint("hearing_decision_id", name="uq_hearing_reopening_decision"),
    )

    hearing_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("hearing_request.id"), index=True
    )
    hearing_decision_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("hearing_decision.id")
    )
    reason: Mapped[ReopeningReason] = mapped_column(str_enum(ReopeningReason, 20))
    asked_on: Mapped[date] = mapped_column(Date)  # the day the household asked
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str] = mapped_column(String(200))


class HearingNotice(UUIDPrimaryKeyMixin, Base):
    """A record that a notice about a hearing was given, like ``NoticeDelivery`` for a decision's.
    Insert-only. It names the day (``hearing_schedule_id``) or the decision
    (``hearing_decision_id``) it told of."""

    __tablename__ = "hearing_notice"
    audit_data_classes = frozenset({"pii", "phi"})

    hearing_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("hearing_request.id"), index=True
    )
    kind: Mapped[HearingNoticeKind] = mapped_column(str_enum(HearingNoticeKind, 20))
    hearing_schedule_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("hearing_schedule.id"), index=True
    )
    hearing_decision_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("hearing_decision.id"), index=True
    )
    language: Mapped[str] = mapped_column(String(5))
    wording_version: Mapped[int] = mapped_column(Integer)
    method: Mapped[DeliveryMethod] = mapped_column(str_enum(DeliveryMethod, 20))
    given_on: Mapped[date] = mapped_column(Date)  # the day it was handed over or mailed
    # Given to this authorized representative, as their copy: the designation's lineage.
    representative_lineage_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str] = mapped_column(String(200))


__all__ = [
    "HearingChannel",
    "HearingDecision",
    "HearingDecisionText",
    "HearingNotice",
    "HearingNoticeKind",
    "HearingOutcome",
    "HearingReopening",
    "HearingRequest",
    "HearingSchedule",
    "ReopeningReason",
]
