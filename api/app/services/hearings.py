"""Fair hearings and appeals (#47): docs/architecture/appeals.md.

Intake, continuation of benefits, scheduling and the hearing officer's decision, built on top of
the determination a household appeals (``docs/architecture/determinations.md``). Nothing here
mutates a ``Determination`` or an ``EligibilitySegment``: a reversal or modification only points a
worker to the application and month to redecide, through the ordinary determine/grant pipeline.

``pending_continuation`` answers exactly the question ``MedicaidChanges.take_effect`` and
``SnapChanges.take_effect`` could not answer before this: whether a household's benefits must keep
going because a timely hearing was requested and not yet decided against them (42 CFR 431.230;
7 CFR 273.15(k)).
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.config import get_settings
from app.models.determinations import Determination
from app.models.hearings import (
    HearingChannel,
    HearingDecision,
    HearingOutcome,
    HearingRequest,
    HearingSchedule,
)
from app.notices.snap import RHODE_ISLAND, decided_on
from app.params import ParameterSet
from app.rules import Program
from app.services.audit import audit_rows
from app.services.determinations import DeterminationService
from app.services.parameters import parameter_set

# Programs whose fair hearing follows Medicaid's rule (42 CFR 431); SNAP follows 7 CFR 273.15.
MEDICAID_PROGRAMS = frozenset({Program.MSP, Program.NON_MAGI_MEDICAID, Program.MAGI_MEDICAID})

# How many working days are in the 7-working-day expedited track (431.244(f)(3)(i)); Saturday=5.
_WEEKEND = (5, 6)


class HearingError(Exception):
    """A hearing request, schedule or decision cannot be recorded as asked."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class AlreadyDecidedError(HearingError):
    """This hearing request already has a decision; a hearing is decided once."""


def business_days_after(start: date, count: int) -> date:
    """``start`` plus ``count`` working days (Saturdays and Sundays skipped; federal holidays are
    not modeled, #47)."""
    day = start
    remaining = count
    while remaining > 0:
        day += timedelta(days=1)
        if day.weekday() not in _WEEKEND:
            remaining -= 1
    return day


@dataclass(frozen=True)
class HearingView:
    """A hearing request with its latest schedule and decision, if any."""

    request: HearingRequest
    schedule: HearingSchedule | None
    decision: HearingDecision | None


class HearingService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.determinations = DeterminationService(session)

    # -- intake ---------------------------------------------------------------------------

    def request(
        self,
        determination: Determination,
        *,
        person_id: uuid.UUID,
        requested_on: date,
        channel: HearingChannel,
        reason: str | None = None,
        continued_benefits_elected: bool = True,
        expedited: bool = False,
    ) -> HearingRequest:
        """Record that ``person_id`` asked for a fair hearing on ``determination``. Recorded even
        when late: lateness decides whether benefits continue (``within_continuation_window``),
        never whether the request itself is recorded."""
        if determination.application_id is None:
            raise HearingError(
                "not_an_application",
                "a hearing can only be asked on a decision about an application",
            )
        if person_id not in (determination.person_id, *determination.other_person_ids):
            raise HearingError("not_about_person", "the determination is not about this person")
        if requested_on > _today():
            raise HearingError("future_date", "the request date cannot be in the future")
        context = current_context()
        row = HearingRequest(
            program=determination.program,
            person_id=person_id,
            other_person_ids=[p for p in determination.other_person_ids if p != person_id],
            application_id=determination.application_id,
            determination_id=determination.id,
            requested_on=requested_on,
            channel=channel,
            reason=reason,
            continued_benefits_elected=continued_benefits_elected,
            expedited=expedited,
            created_by=context.actor_id,
        )
        self.session.add(row)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [row])
        return row

    # -- continuation of benefits -----------------------------------------------------------

    def _action_date(self, determination: Determination, params: ParameterSet | None) -> date:
        """The day a reduction or termination takes effect, read the same way the notice states
        it: for Medicaid, ``medicaid.adverse_action_days`` after the decision; for SNAP,
        ``snap.adverse_action.days`` after it. Both already exist and are reused, not re-derived."""
        params = params or parameter_set(
            self.session, as_of=determination.params_as_of, allow_drafts=get_settings().demo_mode
        )
        decided = decided_on(determination)
        if determination.program in MEDICAID_PROGRAMS:
            days = int(params.get("medicaid.adverse_action_days", decided).number())
        else:
            days = int(params.get("snap.adverse_action.days", decided).number("notice"))
        return decided + timedelta(days=days)

    def within_continuation_window(
        self, hearing: HearingRequest, params: ParameterSet | None = None
    ) -> bool:
        """Whether ``hearing`` was requested in time to keep benefits going: before the date of
        action for Medicaid (431.230), or within the notice period for SNAP (273.15(k)). Both read
        as "on or before the day a reduction or termination takes effect"."""
        determination = self.determinations.get(hearing.determination_id)
        return hearing.requested_on <= self._action_date(determination, params)

    def pending_continuation(
        self, application_id: uuid.UUID, person_id: uuid.UUID, program: Program
    ) -> HearingRequest | None:
        """A hearing request against this application and person that is still keeping benefits
        going: requested in time, with continuation elected (declining it ends continuation even
        if later than the request), and not yet decided against the household. ``None`` when
        nothing blocks a reduction or termination from taking effect."""
        candidates = self.session.scalars(
            select(HearingRequest)
            .where(
                HearingRequest.application_id == application_id,
                HearingRequest.person_id == person_id,
                HearingRequest.program == program,
                HearingRequest.continued_benefits_elected.is_(True),
            )
            .order_by(HearingRequest.requested_on)
        )
        for hearing in candidates:
            if not self.within_continuation_window(hearing):
                continue
            decision = self.decision(hearing.id)
            if decision is None:
                return hearing
            if decision.outcome in (
                HearingOutcome.UPHELD,
                HearingOutcome.DISMISSED,
                HearingOutcome.NO_SHOW,
            ):
                continue  # decided against the household: nothing more to hold up take_effect
            if decision.outcome is HearingOutcome.WITHDRAWN:
                continue
            # REVERSED or MODIFIED: superseded by the redecision, not by take_effect.
            continue
        return None

    # -- scheduling -----------------------------------------------------------------------

    def schedule(
        self,
        hearing: HearingRequest,
        *,
        scheduled_for: datetime,
        adjustment_conference: bool = False,
        location: str | None = None,
    ) -> HearingSchedule:
        if self.decision(hearing.id) is not None:
            raise AlreadyDecidedError(
                "already_decided", "this hearing request has already been decided"
            )
        row = HearingSchedule(
            hearing_request_id=hearing.id,
            scheduled_for=scheduled_for,
            adjustment_conference=adjustment_conference,
            location=location,
            created_by=current_context().actor_id,
        )
        self.session.add(row)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [row])
        return row

    def latest_schedule(self, hearing_request_id: uuid.UUID) -> HearingSchedule | None:
        return self.session.scalars(
            select(HearingSchedule)
            .where(HearingSchedule.hearing_request_id == hearing_request_id)
            .order_by(HearingSchedule.created_at.desc())
            .limit(1)
        ).first()

    # -- decision -------------------------------------------------------------------------

    def decide(
        self,
        hearing: HearingRequest,
        *,
        outcome: HearingOutcome,
        decided_on_day: date,
        rationale: str | None = None,
        redecide_month: date | None = None,
    ) -> HearingDecision:
        """Record the hearing officer's decision. A reversal or modification names the month to
        redecide; the application is always the one the hearing was about. Refuses a second
        decision on the same request (``uq_hearing_decision_request``; checked here too, so the
        caller gets a clear error instead of an integrity error)."""
        if self.decision(hearing.id) is not None:
            raise AlreadyDecidedError(
                "already_decided", "this hearing request has already been decided"
            )
        needs_redecide = outcome in (HearingOutcome.REVERSED, HearingOutcome.MODIFIED)
        if needs_redecide and redecide_month is None:
            raise HearingError(
                "redecide_month_required",
                "a reversal or modification needs the month to redecide",
            )
        if not needs_redecide and redecide_month is not None:
            raise HearingError(
                "redecide_month_not_allowed",
                "only a reversal or modification redecides the application",
            )
        row = HearingDecision(
            hearing_request_id=hearing.id,
            outcome=outcome,
            decided_on=decided_on_day,
            rationale=rationale,
            redecide_application_id=hearing.application_id if needs_redecide else None,
            redecide_month=redecide_month,
            created_by=current_context().actor_id,
        )
        self.session.add(row)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [row])
        return row

    def decision(self, hearing_request_id: uuid.UUID) -> HearingDecision | None:
        return self.session.scalars(
            select(HearingDecision).where(HearingDecision.hearing_request_id == hearing_request_id)
        ).first()

    # -- reading ----------------------------------------------------------------------------

    def get(self, hearing_request_id: uuid.UUID) -> HearingRequest:
        row = self.session.get(HearingRequest, hearing_request_id)
        if row is None:
            raise LookupError(f"hearing request {hearing_request_id} not found")
        return row

    def view(self, hearing_request_id: uuid.UUID) -> HearingView:
        request = self.get(hearing_request_id)
        return HearingView(
            request=request,
            schedule=self.latest_schedule(hearing_request_id),
            decision=self.decision(hearing_request_id),
        )

    def for_application(self, application_id: uuid.UUID) -> list[HearingRequest]:
        return list(
            self.session.scalars(
                select(HearingRequest)
                .where(HearingRequest.application_id == application_id)
                .order_by(HearingRequest.requested_on)
            )
        )


def _today() -> date:
    """The day in Rhode Island, never UTC (the day of a decision or a check is read the same
    way elsewhere, e.g. ``SnapClock``, ``application_status``)."""
    return datetime.now(RHODE_ISLAND).date()


__all__ = [
    "MEDICAID_PROGRAMS",
    "AlreadyDecidedError",
    "HearingError",
    "HearingService",
    "HearingView",
    "business_days_after",
]
