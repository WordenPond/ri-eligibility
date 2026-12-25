"""A fair hearing as the API shows it (#47): docs/architecture/appeals.md."""

import uuid
from datetime import date, datetime
from typing import Self

from pydantic import BaseModel, Field, field_validator

from app.models.hearings import (
    HearingChannel,
    HearingDecision,
    HearingOutcome,
    HearingRequest,
    HearingSchedule,
)
from app.notices.snap import RHODE_ISLAND
from app.rules import Program
from app.schemas.determination import ReplayOut
from app.services.hearing_deadline import HearingDeadline
from app.services.hearings import HearingView


class RequestHearingIn(BaseModel):
    determination_id: uuid.UUID
    requested_on: date
    channel: HearingChannel
    reason: str | None = None
    continued_benefits_elected: bool = True
    expedited: bool = False
    # Who is asking: the determination's own person by default, but any household member named
    # on it (``other_person_ids``) may ask for their own hearing (7 CFR 273.15(a); #47).
    person_id: uuid.UUID | None = None


class HearingRequestOut(BaseModel):
    id: uuid.UUID
    program: Program
    person_id: uuid.UUID
    application_id: uuid.UUID
    determination_id: uuid.UUID
    requested_on: date
    channel: HearingChannel
    reason: str | None
    continued_benefits_elected: bool
    expedited: bool
    created_at: datetime
    created_by: str

    @classmethod
    def of(cls, row: HearingRequest) -> Self:
        return cls(
            id=row.id,
            program=row.program,
            person_id=row.person_id,
            application_id=row.application_id,
            determination_id=row.determination_id,
            requested_on=row.requested_on,
            channel=row.channel,
            reason=row.reason,
            continued_benefits_elected=row.continued_benefits_elected,
            expedited=row.expedited,
            created_at=row.created_at,
            created_by=row.created_by,
        )


class ScheduleHearingIn(BaseModel):
    scheduled_for: datetime
    adjustment_conference: bool = False
    location: str | None = Field(default=None, max_length=200)

    @field_validator("scheduled_for")
    @classmethod
    def in_rhode_island(cls, value: datetime) -> datetime:
        """A time given without its zone is the time in Rhode Island, never the server's."""
        return value.replace(tzinfo=RHODE_ISLAND) if value.tzinfo is None else value


class HearingScheduleOut(BaseModel):
    id: uuid.UUID
    hearing_request_id: uuid.UUID
    scheduled_for: datetime
    adjustment_conference: bool
    location: str | None
    created_at: datetime
    created_by: str

    @classmethod
    def of(cls, row: HearingSchedule) -> Self:
        return cls(
            id=row.id,
            hearing_request_id=row.hearing_request_id,
            scheduled_for=row.scheduled_for,
            adjustment_conference=row.adjustment_conference,
            location=row.location,
            created_at=row.created_at,
            created_by=row.created_by,
        )


class DecideHearingIn(BaseModel):
    outcome: HearingOutcome
    decided_on: date
    rationale: str | None = None
    redecide_month: date | None = None


class HearingDecisionOut(BaseModel):
    id: uuid.UUID
    hearing_request_id: uuid.UUID
    outcome: HearingOutcome
    decided_on: date
    rationale: str | None
    redecide_application_id: uuid.UUID | None
    redecide_month: date | None
    created_at: datetime
    created_by: str

    @classmethod
    def of(cls, row: HearingDecision) -> Self:
        return cls(
            id=row.id,
            hearing_request_id=row.hearing_request_id,
            outcome=row.outcome,
            decided_on=row.decided_on,
            rationale=row.rationale,
            redecide_application_id=row.redecide_application_id,
            redecide_month=row.redecide_month,
            created_at=row.created_at,
            created_by=row.created_by,
        )


class HearingViewOut(BaseModel):
    """A hearing request with its latest schedule and decision, if any. ``decide_by``: the last day
    to decide it, with the delays the law excuses; null when that limit is not on record, or while
    one of those delays goes on (``on_hold``)."""

    request: HearingRequestOut
    schedule: HearingScheduleOut | None
    decision: HearingDecisionOut | None
    decide_by: date | None
    on_hold: bool

    @classmethod
    def of(cls, view: HearingView, deadline: HearingDeadline) -> Self:
        return cls(
            request=HearingRequestOut.of(view.request),
            schedule=HearingScheduleOut.of(view.schedule) if view.schedule else None,
            decision=HearingDecisionOut.of(view.decision) if view.decision else None,
            decide_by=deadline.decide_by,
            on_hold=deadline.on_hold,
        )


class HearingOfficerViewOut(BaseModel):
    """What a hearing officer sees: the hearing record beside the replayed determination trace
    (``docs/architecture/determinations.md#replay``)."""

    view: HearingViewOut
    replay: ReplayOut


__all__ = [
    "DecideHearingIn",
    "HearingDecisionOut",
    "HearingOfficerViewOut",
    "HearingRequestOut",
    "HearingScheduleOut",
    "HearingViewOut",
    "RequestHearingIn",
    "ScheduleHearingIn",
]
