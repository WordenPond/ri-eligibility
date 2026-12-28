"""A fair hearing as the API shows it (#47): docs/architecture/appeals.md."""

import uuid
from datetime import date, datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.models.hearings import (
    HearingChannel,
    HearingDecision,
    HearingDecisionText,
    HearingOutcome,
    HearingReopening,
    HearingRequest,
    HearingSchedule,
    ReopeningReason,
)
from app.notices import Language
from app.notices.snap import RHODE_ISLAND
from app.rules import Program
from app.schemas.determination import ReplayOut
from app.services.hearing_deadline import HearingDeadline
from app.services.hearings import HearingView, Told, Written

Words = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000)]


class RequestHearingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    determination_id: uuid.UUID
    requested_on: date
    channel: HearingChannel
    reason: str | None = Field(default=None, max_length=2000)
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
    model_config = ConfigDict(extra="forbid")

    scheduled_for: datetime
    adjustment_conference: bool = False
    location: str | None = Field(default=None, max_length=200)
    # A SNAP household asked for less notice, to have its hearing sooner (7 CFR 273.15(l)).
    less_notice: bool = False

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
    less_notice: bool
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
            less_notice=row.less_notice,
            created_at=row.created_at,
            created_by=row.created_by,
        )


class WrittenDecisionIn(BaseModel):
    """What the hearing officer wrote, in one language, as the household will read it. On the
    merits every part is needed; a dismissal has only ``conclusions``, its reasons."""

    model_config = ConfigDict(extra="forbid")

    language: Language
    conclusions: Words
    facts: Words | None = None
    evidence: Words | None = None
    regulations: Words | None = None
    effect: Words | None = None

    def written(self) -> Written:
        return Written(**self.model_dump())


class WrittenDecisionOut(BaseModel):
    language: Language
    conclusions: str
    facts: str | None
    evidence: str | None
    regulations: str | None
    effect: str | None
    created_at: datetime
    created_by: str

    @classmethod
    def of(cls, row: HearingDecisionText) -> Self:
        return cls(
            language=Language(row.language),
            conclusions=row.conclusions,
            facts=row.facts,
            evidence=row.evidence,
            regulations=row.regulations,
            effect=row.effect,
            created_at=row.created_at,
            created_by=row.created_by,
        )


class DecideHearingIn(BaseModel):
    """``written``: needed on the merits and for a dismissal. ``withdrawn_orally``: needed when a
    SNAP household withdrew."""

    model_config = ConfigDict(extra="forbid")

    outcome: HearingOutcome
    decided_on: date
    rationale: str | None = Field(default=None, max_length=2000)
    redecide_month: date | None = None
    written: WrittenDecisionIn | None = None
    withdrawn_orally: bool | None = None


class ReopenHearingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asked_on: date  # the day the household asked


class ReopeningOut(BaseModel):
    reason: ReopeningReason
    asked_on: date
    created_at: datetime
    created_by: str

    @classmethod
    def of(cls, row: HearingReopening) -> Self:
        return cls(
            reason=row.reason,
            asked_on=row.asked_on,
            created_at=row.created_at,
            created_by=row.created_by,
        )


class ToldOut(BaseModel):
    """Whether the household, and every representative who gets a copy, was given the notice.
    ``by``: the last day to, if there is one. ``in_time``: null while it can still be given in
    time, or when there is no last day."""

    given_on: date | None
    by: date | None
    copies_owed: int
    in_time: bool | None

    @classmethod
    def of(cls, told: Told) -> Self:
        return cls(
            given_on=told.given_on,
            by=told.by,
            copies_owed=len(told.owed),
            in_time=told.in_time,
        )


class HearingDecisionOut(BaseModel):
    id: uuid.UUID
    hearing_request_id: uuid.UUID
    outcome: HearingOutcome
    decided_on: date
    rationale: str | None
    redecide_application_id: uuid.UUID | None
    redecide_month: date | None
    withdrawn_orally: bool | None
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
            withdrawn_orally=row.withdrawn_orally,
            created_at=row.created_at,
            created_by=row.created_by,
        )


class HearingViewOut(BaseModel):
    """A hearing request with its latest schedule and decision, if any. ``decide_by``: the last day
    to decide it, with the delays the law excuses; null when that limit is not on record, or while
    one of those delays goes on (``on_hold``). ``day_notice``: whether the household was told of the
    day set for the hearing itself; ``decision_notice``: of how it ended. ``reinstate_until``: the
    last day a SNAP household that withdrew by word of mouth can ask for its hearing back, once its
    letter was given."""

    request: HearingRequestOut
    schedule: HearingScheduleOut | None
    decision: HearingDecisionOut | None
    decide_by: date | None
    on_hold: bool
    written: list[WrittenDecisionOut]
    reopenings: list[ReopeningOut]
    day_notice: ToldOut | None
    decision_notice: ToldOut | None
    reinstate_until: date | None

    @classmethod
    def of(cls, view: HearingView, deadline: HearingDeadline) -> Self:
        return cls(
            request=HearingRequestOut.of(view.request),
            schedule=HearingScheduleOut.of(view.schedule) if view.schedule else None,
            decision=HearingDecisionOut.of(view.decision) if view.decision else None,
            decide_by=deadline.decide_by,
            on_hold=deadline.on_hold,
            written=[WrittenDecisionOut.of(t) for t in view.texts.values()],
            reopenings=[ReopeningOut.of(r) for r in view.reopenings],
            day_notice=ToldOut.of(view.day_told) if view.day_told else None,
            decision_notice=ToldOut.of(view.decision_told) if view.decision_told else None,
            reinstate_until=view.reinstate_until,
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
    "ReopenHearingIn",
    "RequestHearingIn",
    "ScheduleHearingIn",
    "WrittenDecisionIn",
    "WrittenDecisionOut",
]
