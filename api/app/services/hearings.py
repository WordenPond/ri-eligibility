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

from sqlalchemy import ColumnElement, exists, func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.config import get_settings
from app.models.application import Application
from app.models.determinations import Determination
from app.models.hearings import (
    HearingChannel,
    HearingDecision,
    HearingDecisionText,
    HearingNotice,
    HearingOutcome,
    HearingReopening,
    HearingRequest,
    HearingSchedule,
    ReopeningReason,
)
from app.models.notices import DeliveryMethod
from app.notices import Language
from app.notices.snap import RHODE_ISLAND, decided_on
from app.params import ParameterError, ParameterSet
from app.rules import Program
from app.services.audit import audit_rows
from app.services.determinations import DeterminationService
from app.services.parameters import parameter_set
from app.services.representatives import Designation, Representatives

# Programs whose fair hearing follows Medicaid's rule (42 CFR 431); SNAP follows 7 CFR 273.15.
MEDICAID_PROGRAMS = frozenset({Program.MSP, Program.NON_MAGI_MEDICAID, Program.MAGI_MEDICAID})

# How many working days are in the 7-working-day expedited track (431.244(f)(3)(i)); Saturday=5.
_WEEKEND = (5, 6)


# Decided on the merits, after a hearing: the decision has to be written in full.
MERITS = frozenset({HearingOutcome.UPHELD, HearingOutcome.REVERSED, HearingOutcome.MODIFIED})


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


def stands() -> ColumnElement[bool]:
    """For a query of decisions: the hearing was not reopened after it."""
    return ~exists().where(HearingReopening.hearing_decision_id == HearingDecision.id)


@dataclass(frozen=True)
class Written:
    """What the hearing officer wrote about a decision, in one language. On the merits, all of it
    is needed: findings of fact and conclusions of law, separately (R.I. Gen. Laws 42-35-12), the
    evidence and the regulations (42 CFR 431.244(d), (e); 7 CFR 273.15(q)(2)), and what it means
    for the household in plain words (210-RICR-10-05-2 section 2.3.2(C)). A dismissal needs only
    its reasons."""

    language: Language
    conclusions: str
    facts: str | None = None
    evidence: str | None = None
    regulations: str | None = None
    effect: str | None = None

    @property
    def whole(self) -> bool:
        return all((self.conclusions, self.facts, self.evidence, self.regulations, self.effect))


@dataclass(frozen=True)
class Told:
    """Whether everyone who has to be told of a hearing's day, or of its decision, was.
    ``given_on``: when the household first was. ``by``: the last day to tell them, when there is
    one. ``owed``: the representatives whose copy was not given. ``in_time``: they were all told by
    then; None while someone still has to be, and the last day is not over."""

    given_on: date | None
    by: date | None
    owed: tuple[uuid.UUID, ...]
    in_time: bool | None

    @property
    def complete(self) -> bool:
        return self.given_on is not None and not self.owed


@dataclass(frozen=True)
class HearingView:
    """A hearing request with the latest day set for it, and its decision if it has one that
    stands. ``texts``: what was written about that decision, by language."""

    request: HearingRequest
    schedule: HearingSchedule | None
    decision: HearingDecision | None
    texts: dict[str, HearingDecisionText]
    reopenings: list[HearingReopening]
    day_told: Told | None
    decision_told: Told | None
    reinstate_until: date | None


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
                # A SNAP household that withdrew by word of mouth can still take it back: nothing
                # is reduced before its days to do so are over (273.15(k)(2)(v)).
                if self.may_reinstate(hearing, decision):
                    return hearing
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
        less_notice: bool = False,
    ) -> HearingSchedule:
        """``less_notice``: a SNAP household asked for less notice than it has a right to, to have
        its hearing sooner (7 CFR 273.15(l)). Medicaid's rule has no such choice."""
        if self.decision(hearing.id) is not None:
            raise AlreadyDecidedError(
                "already_decided", "this hearing request has already been decided"
            )
        if less_notice and hearing.program is not Program.SNAP:
            raise HearingError(
                "less_notice_not_allowed", "only a SNAP household can ask for less notice"
            )
        row = HearingSchedule(
            hearing_request_id=hearing.id,
            scheduled_for=scheduled_for,
            adjustment_conference=adjustment_conference,
            location=location,
            less_notice=less_notice,
            created_by=current_context().actor_id,
        )
        self.session.add(row)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [row])
        return row

    def latest_schedule(
        self, hearing_request_id: uuid.UUID, *, conferences: bool = True
    ) -> HearingSchedule | None:
        """The latest day set, since the hearing was last reopened if it was. ``conferences``:
        an adjustment conference counts too."""
        reopened = self.session.scalar(
            select(func.max(HearingReopening.created_at)).where(
                HearingReopening.hearing_request_id == hearing_request_id
            )
        )
        query = select(HearingSchedule).where(
            HearingSchedule.hearing_request_id == hearing_request_id
        )
        if reopened is not None:
            query = query.where(HearingSchedule.created_at > reopened)
        if not conferences:
            query = query.where(HearingSchedule.adjustment_conference.is_(False))
        return self.session.scalars(
            query.order_by(HearingSchedule.created_at.desc()).limit(1)
        ).first()

    # -- telling the household ------------------------------------------------------------

    def copies_due(self, hearing: HearingRequest, on: date, before: datetime) -> list[Designation]:
        """The authorized representatives who get a copy of a notice about a hearing dated ``on``,
        as on record at ``before``: every one of a SNAP household, since the hearing office copies
        them on all it sends the household (210-RICR-10-05-2 sections 2.3.1(B), (F)(1)); of a
        Medicaid applicant, those who may receive notices (42 CFR 435.923(b)(3), (4))."""
        person = hearing.person_id
        if hearing.program is Program.SNAP:
            application = self.session.get(Application, hearing.application_id)
            assert application is not None  # noqa: S101 (a request names one on record)
            person = application.applicant_person_id  # who a household's designation is about
        found = Representatives(self.session).in_force({person}, on, before)
        return [d for d in found if hearing.program is Program.SNAP or d.value.gets_notices]

    def notices(self, about: HearingSchedule | HearingDecision) -> list[HearingNotice]:
        """Every record of the notice of this day, or of this decision, being given."""
        column = (
            HearingNotice.hearing_schedule_id
            if isinstance(about, HearingSchedule)
            else HearingNotice.hearing_decision_id
        )
        return list(
            self.session.scalars(
                select(HearingNotice)
                .where(column == about.id)
                .order_by(HearingNotice.given_on, HearingNotice.created_at)
            )
        )

    def told(self, hearing: HearingRequest, about: HearingSchedule | HearingDecision) -> Told:
        """Who was told, and whether in time. No last day when the figure it needs is not on
        record or not reviewed."""
        given: dict[uuid.UUID | None, date] = {}
        first = None  # who gets a copy is settled when the household is first told
        for notice in self.notices(about):
            given.setdefault(notice.representative_lineage_id, notice.given_on)
            if notice.representative_lineage_id is None and first is None:
                first = notice.created_at
        now = self.session.scalars(select(func.now())).one()
        dated = about.created_at.astimezone(RHODE_ISLAND).date()
        due = [d.row.lineage_id for d in self.copies_due(hearing, dated, first or now)]
        owed = tuple(d for d in due if d not in given)
        by = self._tell_by(hearing, about)
        days = [given[who] for who in (None, *due) if who in given]
        in_time: bool | None = None
        if by is not None:
            if None in given and not owed:
                in_time = max(days) <= by
            elif _today() > by:
                in_time = False
        return Told(given.get(None), by, owed, in_time)

    def _tell_by(
        self, hearing: HearingRequest, about: HearingSchedule | HearingDecision
    ) -> date | None:
        """The last day to give the notice."""
        try:
            return self._last_day(hearing, about)
        except ParameterError:
            return None

    def _last_day(
        self, hearing: HearingRequest, about: HearingSchedule | HearingDecision
    ) -> date | None:
        if isinstance(about, HearingSchedule):
            day = about.scheduled_for.astimezone(RHODE_ISLAND).date()
            if about.less_notice or hearing.expedited:
                return day - timedelta(days=1)  # any time before it
            days = self._figure("hearing.notice_days", about.created_at, "notice")
            return day - timedelta(days=days)
        if about.withdrawn_orally and hearing.program is Program.SNAP:
            days = self._figure("snap.hearing.withdrawal_days", about.created_at, "confirm")
            return about.decided_on + timedelta(days=days)
        return None

    def _figure(self, parameter: str, moment: datetime, key: str) -> int:
        params = parameter_set(self.session, allow_drafts=get_settings().demo_mode)
        return int(params.get(parameter, moment.astimezone(RHODE_ISLAND).date()).number(key))

    # -- decision -------------------------------------------------------------------------

    def decide(
        self,
        hearing: HearingRequest,
        *,
        outcome: HearingOutcome,
        decided_on_day: date,
        rationale: str | None = None,
        redecide_month: date | None = None,
        written: Written | None = None,
        withdrawn_orally: bool | None = None,
    ) -> HearingDecision:
        """Record the hearing officer's decision. A reversal or modification names the month to
        redecide; the application is always the one the hearing was about. ``written``: the
        decision in the hearing officer's words, needed on the merits and for a dismissal.
        ``withdrawn_orally``: needed for a SNAP withdrawal. Refuses a second decision on the same
        request until it is reopened (``uq_hearing_decision_round``; checked here too, so the
        caller gets a clear error instead of an integrity error), and a no-show when the household
        was not told of the day in time: a hearing is held only after adequate notice (42 CFR
        431.240(a)(2); 7 CFR 273.15(l)), so it can't be dismissed for missing one (decision of
        2026-12-25)."""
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
        self.lock(hearing)
        if self.decision(hearing.id) is not None:
            raise AlreadyDecidedError(
                "already_decided", "this hearing request has already been decided"
            )
        if written is None or (outcome in MERITS and not written.whole):
            if outcome in MERITS:
                raise HearingError(
                    "written_decision_required",
                    "a decision on the merits needs its facts, reasons, evidence, regulations "
                    "and what it means for the household",
                )
            if outcome is HearingOutcome.DISMISSED:
                raise HearingError("reasons_required", "a dismissal needs its reasons")
        withdrawn = outcome is HearingOutcome.WITHDRAWN
        if withdrawn and hearing.program is Program.SNAP and withdrawn_orally is None:
            raise HearingError(
                "withdrawn_how_required",
                "say whether the household withdrew in writing or by word of mouth",
            )
        if outcome is HearingOutcome.NO_SHOW:
            self._was_told(hearing)
        row = HearingDecision(
            hearing_request_id=hearing.id,
            round=1 + len(self.reopenings(hearing.id)),
            withdrawn_orally=withdrawn_orally if withdrawn else None,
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
        if written is not None:
            self._write(row, written)
        return row

    def _was_told(self, hearing: HearingRequest) -> None:
        """Raises ``HearingError`` unless the day set for the hearing has come, and everyone who
        had to be told of it was, in time."""
        schedule = self.latest_schedule(hearing.id, conferences=False)
        if schedule is None:
            raise HearingError("no_day_set", "no day was set for the hearing")
        if schedule.scheduled_for > self.session.scalars(select(func.now())).one():
            raise HearingError("not_held_yet", "the hearing's day and time have not come yet")
        told = self.told(hearing, schedule)
        if told.by is None:
            raise HearingError(
                "parameters_not_reviewed", "a person has to review the days of notice first"
            )
        if not told.in_time:
            raise HearingError(
                "not_told_in_time",
                "the household, or its representative, was not given the notice of the hearing in "
                "time: set a new day",
            )

    def write(self, hearing: HearingRequest, written: Written) -> HearingDecisionText:
        """Record the decision's words in another language, or correct them before the notice in
        that language is given."""
        self.lock(hearing)
        decision = self.decision(hearing.id)
        if decision is None:
            raise HearingError("not_decided", "the hearing is not decided")
        if decision.outcome in MERITS and not written.whole:
            raise HearingError(
                "written_decision_required",
                "a decision on the merits needs its facts, reasons, evidence, regulations and "
                "what it means for the household",
            )
        if any(n.language == written.language.value for n in self.notices(decision)):
            raise HearingError(
                "already_given", "the notice was already given in this language, in these words"
            )
        return self._write(decision, written)

    def _write(self, decision: HearingDecision, written: Written) -> HearingDecisionText:
        row = HearingDecisionText(
            hearing_request_id=decision.hearing_request_id,
            hearing_decision_id=decision.id,
            language=written.language.value,
            facts=written.facts,
            conclusions=written.conclusions,
            evidence=written.evidence,
            regulations=written.regulations,
            effect=written.effect,
            created_by=current_context().actor_id,
        )
        self.session.add(row)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [row])
        return row

    def texts(self, hearing_decision_id: uuid.UUID) -> dict[str, HearingDecisionText]:
        """What was written about a decision, the latest in each language."""
        rows = self.session.scalars(
            select(HearingDecisionText)
            .where(HearingDecisionText.hearing_decision_id == hearing_decision_id)
            .order_by(HearingDecisionText.created_at)
        )
        return {row.language: row for row in rows}

    def decision(self, hearing_request_id: uuid.UUID) -> HearingDecision | None:
        """The decision that stands: none once the hearing was reopened after it."""
        return self.session.scalars(
            select(HearingDecision).where(
                HearingDecision.hearing_request_id == hearing_request_id, stands()
            )
        ).first()

    # -- a hearing that goes on after all ---------------------------------------------------

    def reopen(
        self, hearing: HearingRequest, *, reason: ReopeningReason, asked_on: date
    ) -> HearingReopening:
        """The hearing goes on, and its decision no longer stands. ``REINSTATED``: a SNAP
        household that withdrew by word of mouth asked for it back (7 CFR 273.15(j)(2)); its time
        limit starts again on ``asked_on``. Asked for later than its days to do so, it is still
        recorded: the agency has to reinstate a timely one, and may a late one. ``GOOD_CAUSE``:
        the hearing officer found good cause for not appearing (210-RICR-10-05-2 section
        2.3.1(E)(3), (4)), for a no-show; the time limit goes on from the first request."""
        self.lock(hearing)
        decision = self.decision(hearing.id)
        if decision is None:
            raise HearingError("not_over", "the hearing is not over")
        fits = (
            decision.outcome is HearingOutcome.NO_SHOW
            if reason is ReopeningReason.GOOD_CAUSE
            else hearing.program is Program.SNAP and bool(decision.withdrawn_orally)
        )
        if not fits:
            raise HearingError(
                "cannot_reopen", "this hearing did not end in a way that can be undone so"
            )
        if not decision.decided_on <= asked_on <= _today():
            raise HearingError(
                "asked_on_out_of_range",
                "the day the household asked is between the day the hearing ended and today",
            )
        row = HearingReopening(
            hearing_request_id=hearing.id,
            hearing_decision_id=decision.id,
            reason=reason,
            asked_on=asked_on,
            created_by=current_context().actor_id,
        )
        self.session.add(row)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [row])
        return row

    def reopenings(self, hearing_request_id: uuid.UUID) -> list[HearingReopening]:
        return list(
            self.session.scalars(
                select(HearingReopening)
                .where(HearingReopening.hearing_request_id == hearing_request_id)
                .order_by(HearingReopening.created_at)
            )
        )

    def counts_from(self, hearing: HearingRequest) -> date:
        """The day the time limit runs from: the request, or the latest day a withdrawn one was
        asked back (7 CFR 273.15(j)(2))."""
        again = [
            r.asked_on
            for r in self.reopenings(hearing.id)
            if r.reason is ReopeningReason.REINSTATED
        ]
        return max(again, default=hearing.requested_on)

    def may_reinstate(self, hearing: HearingRequest, decision: HearingDecision) -> bool:
        """Whether a SNAP household that withdrew by word of mouth still has time to ask for its
        hearing back: 10 days from receiving the letter that confirms it, which one not given yet
        hasn't started. A figure that is not on record or not reviewed ends no one's benefits."""
        if hearing.program is not Program.SNAP or not decision.withdrawn_orally:
            return False
        try:
            until = self.reinstate_until(decision)
        except ParameterError:
            return True
        return until is None or _today() <= until

    def _until(self, hearing: HearingRequest, decision: HearingDecision | None) -> date | None:
        if decision is None or not decision.withdrawn_orally or hearing.program is not Program.SNAP:
            return None
        try:
            return self.reinstate_until(decision)
        except ParameterError:
            return None

    def reinstate_until(self, decision: HearingDecision) -> date | None:
        """The last of those days, counted from when the household's letter was handed over, or
        when a mailed one is taken to have come. None before it was given."""
        given = [n for n in self.notices(decision) if n.representative_lineage_id is None]
        if not given:
            return None
        parameter, moment = "snap.hearing.withdrawal_days", decision.created_at
        first = given[0]
        days = self._figure(parameter, moment, "reinstate")
        if first.method is DeliveryMethod.BY_MAIL:
            days += self._figure(parameter, moment, "after_mailing")
        return first.given_on + timedelta(days=days)

    def lock(self, hearing: HearingRequest) -> None:
        """Waits for anyone else recording something that this hearing's state decides."""
        key = func.hashtextextended(f"hearing:{hearing.id}", 0)
        self.session.execute(select(func.pg_advisory_xact_lock(key)))

    # -- reading ----------------------------------------------------------------------------

    def get(self, hearing_request_id: uuid.UUID) -> HearingRequest:
        row = self.session.get(HearingRequest, hearing_request_id)
        if row is None:
            raise LookupError(f"hearing request {hearing_request_id} not found")
        return row

    def view(self, hearing_request_id: uuid.UUID) -> HearingView:
        request = self.get(hearing_request_id)
        decision = self.decision(hearing_request_id)
        day = None if decision else self.latest_schedule(hearing_request_id, conferences=False)
        return HearingView(
            request=request,
            schedule=self.latest_schedule(hearing_request_id),
            decision=decision,
            texts=self.texts(decision.id) if decision is not None else {},
            reopenings=self.reopenings(hearing_request_id),
            day_told=self.told(request, day) if day is not None else None,
            decision_told=self.told(request, decision) if decision is not None else None,
            reinstate_until=self._until(request, decision),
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
    "MERITS",
    "AlreadyDecidedError",
    "HearingError",
    "HearingService",
    "HearingView",
    "Told",
    "Written",
    "business_days_after",
    "stands",
]
