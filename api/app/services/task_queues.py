"""What is waiting on a worker (#48): applications to decide, notices to give and changes to
decide. docs/architecture/task-queues.md.

Nothing is stored for the queues: each is worked out from the applications, determinations,
notices given and evidence on record, so it can't disagree with them.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal, cast

from pydantic import BaseModel
from sqlalchemy import ColumnElement, exists, func, nulls_last, or_, select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.base import Base
from app.db.temporal import EvidenceBase
from app.facts.types import DEADLINE_DELAY, INFORMATION_REQUEST, RENEWAL_CHECK
from app.models.application import Application, ApplicationPerson, SnapJoined
from app.models.application_draft import ApplicationDraft
from app.models.case import Case
from app.models.determinations import Determination
from app.models.facts import PersonFact
from app.models.financial import ResourceOwnership, ResourceValuation
from app.models.hearings import HearingDecision, HearingNotice, HearingRequest, HearingSchedule
from app.models.household import Relationship
from app.models.notices import NoticeDelivery
from app.models.person import NameUse, PersonName
from app.models.restoration import RestorationRecord
from app.notices.medicaid import PROGRAMS
from app.params import ParameterError, ParameterSet
from app.rules import Outcome, Program
from app.rules.programs.snap.certification import add_months
from app.rules.programs.snap.eligibility import snap_eligibility
from app.schemas.notice import NOT_A_DECISIONS
from app.schemas.person_case import ApplicationKind
from app.schemas.task_queues import (
    ChangeTaskOut,
    DecideTaskOut,
    HearingTaskOut,
    NoticeTaskOut,
    ReminderTaskOut,
    RenewalTaskOut,
    RestoreTaskOut,
    TasksOut,
    UnfinishedTaskOut,
)
from app.services.cases import CaseService
from app.services.determinations import DeterminationService
from app.services.ead_applications import EadApplicationService
from app.services.hearing_deadline import hearing_deadline
from app.services.hearings import HearingService, stands
from app.services.ltss_applications import LtssApplicationService
from app.services.magi_applications import MagiApplicationService
from app.services.msp_applications import MspApplicationService
from app.services.notices import NoNoticeError, NoticeService, still_to_ask
from app.services.parameters import parameter_set
from app.services.person import PersonService
from app.services.renewals_due import RenewalsDue
from app.services.representatives import CODE as REPRESENTATIVE
from app.services.snap_changes import SnapChanges
from app.services.snap_clock import SnapClock
from app.services.ssi_applications import ApplicationService, Shown

DECIDED = (Outcome.PASS, Outcome.FAIL)
# The rule that decides each kind of application, and so has its notice.
RULES: dict[str, ApplicationKind] = {
    snap_eligibility.id: "snap",
    **PROGRAMS,  # type: ignore[dict-item]
}
# Records that say nothing about a person's circumstances: a query of the clearinghouse, that a
# source was asked to renew them (what it found is its own record), why a deadline was missed, and
# that something was asked for (what it says, once it comes, is recorded as evidence).
NOT_A_CHANGE = frozenset({"nac_query", RENEWAL_CHECK, DEADLINE_DELAY, INFORMATION_REQUEST})
# How many days ahead of renewal_due_date each program's own renewal notice must go out
# (docs/research/01-ri-medicaid-medicare.md section 4.3): shown this far ahead of time, so a
# worker sees it before the notice is due. SNAP is shown once the window of its notice of
# expiration opens instead (snap.certification.expiration_notice, 7 CFR 273.14(b)(1)(i); #45).
# EAD and LTSS share one case (Program.NON_MAGI_MEDICAID)
# and the same 30-day IHCC figure, cited by whichever of their own parameter files applies; the
# cutoff is queried once with EAD's (abd.renewal_notice_days, the lower program-level id), and
# which citation actually applies to a given case is resolved per case in ``_renewal_kind``.
RENEWAL_NOTICE_DAYS: dict[Program, str] = {
    Program.MSP: "msp.renewal_notice_days",
    Program.NON_MAGI_MEDICAID: "abd.renewal_notice_days",
    Program.MAGI_MEDICAID: "magi.renewal.notice_days",
}
_EAD_LTSS: dict[str, ApplicationKind] = {"ead": "ead", "ltss": "ltss"}


def _medicaid(session: Session) -> dict[ApplicationKind, ApplicationService[Any, Any]]:
    return {
        "msp": MspApplicationService(session),
        "ead": EadApplicationService(session),
        "ltss": LtssApplicationService(session),
        "magi": MagiApplicationService(session),
    }


def _month(row: Determination) -> date | None:
    found = row.dates.get("benefit_month") or row.dates.get("service_month")
    return date.fromisoformat(found) if found else None


def _evidence_models() -> list[Any]:
    """Every kind of evidence kept about a person, outside the schema of federal tax
    information."""
    found = []
    for mapper in Base.registry.mappers:
        model = mapper.class_
        if (
            issubclass(model, EvidenceBase)
            and hasattr(model, "person_id")
            and model.__table__.schema is None
            and model.__module__.startswith("app.")  # never a scratch table of a test
        ):
            found.append(model)
    return sorted(found, key=lambda m: m.__tablename__)


@dataclass
class _Read:
    rows: list[Base]
    people: set[uuid.UUID]


class TaskQueues:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.medicaid = _medicaid(session)

    def read(self) -> Shown[TasksOut]:
        read = _Read(rows=[], people=set())
        to_decide = self._to_decide(read)
        notices = self._notices(read)
        changes = self._changes(read)
        renewals = self._renewals(read)
        restorations = self._restorations(read)
        reminders = self._reminders(read)
        hearings = self._hearings(read)
        unfinished = self._unfinished(read)
        names = self._names(read.people)
        read.rows.extend(names.values())

        def named[T: BaseModel](tasks: list[T]) -> list[T]:
            def one(task: T) -> T:
                n = names.get(task.person_id)  # type: ignore[attr-defined]
                given = {"given_name": n.given_name, "family_name": n.family_name} if n else {}
                return task.model_copy(update=given)

            return [one(t) for t in tasks]

        out = TasksOut(
            to_decide=named(to_decide),
            notices=named(notices),
            changes=named(changes),
            renewals=named(renewals),
            restorations=named(restorations),
            reminders=named(reminders),
            hearings=named(hearings),
            unfinished=unfinished,
        )
        return Shown(out, read.rows)

    # -- applications saved to finish later (#42) -----------------------------------------------

    def _unfinished(self, read: _Read) -> list[UnfinishedTaskOut]:
        rows = self.session.scalars(
            select(ApplicationDraft)
            .where(ApplicationDraft.closed_at.is_(None))
            .order_by(
                nulls_last(ApplicationDraft.application_date.asc()), ApplicationDraft.saved_at
            )
        ).all()
        read.rows.extend(rows)
        return [
            UnfinishedTaskOut(
                submission_key=r.submission_key,
                form=r.form,
                application_date=r.application_date,
                saved_at=r.saved_at,
            )
            for r in rows
        ]

    # -- applications to decide ----------------------------------------------------------------

    def _to_decide(self, read: _Read) -> list[DecideTaskOut]:
        """Applications not approved or denied yet, the oldest first. For SNAP, whom it waits on
        and the days that count (snap-clock.md)."""
        found: list[DecideTaskOut] = []
        clock = SnapClock(self.session)
        snap = self.session.scalars(
            select(Application).where(Application.program == Program.SNAP)
        ).all()
        for application in snap:
            try:
                timed = clock.clock(application)
            except ParameterError:
                timed = None  # the days to decide are not on record: say nothing of them
            if timed is not None and timed.decided:
                continue
            if timed is None and self._snap_decided(application):
                continue
            read.rows.append(application)
            if timed is not None:
                read.rows.extend(timed.rows)
            found.append(
                DecideTaskOut(
                    application_id=application.id,
                    kind="snap",
                    application_date=application.application_date,
                    person_id=application.applicant_person_id,
                    waiting_on=timed.waiting_on if timed else None,
                    decide_by=timed.decide_by if timed else None,
                    may_deny_from=timed.first_denial if timed else None,
                    still_missing=len(timed.still_missing) if timed else None,
                )
            )
        for kind, service in self.medicaid.items():
            for application in service.undecided():
                read.rows.append(application)
                found.append(
                    DecideTaskOut(
                        application_id=application.id,
                        kind=kind,
                        application_date=application.application_date,
                        person_id=application.applicant_person_id,
                        waiting_on=None,
                        decide_by=None,
                        may_deny_from=None,
                        still_missing=None,
                    )
                )
        read.people.update(t.person_id for t in found)
        return sorted(found, key=lambda t: (t.application_date, str(t.application_id)))

    def _snap_decided(self, application: Application) -> bool:
        return (
            self.session.scalar(
                select(Determination.id)
                .where(
                    Determination.application_id == application.id,
                    Determination.rule_id == snap_eligibility.id,
                    Determination.outcome.in_(DECIDED),
                )
                .limit(1)
            )
            is not None
        )

    # -- notices to give -----------------------------------------------------------------------

    def _notices(self, read: _Read) -> list[NoticeTaskOut]:
        """The latest decision for each application, person and month that has a notice, when
        no notice of it is recorded as given. A reduction or an end takes effect only then."""
        rows = self.session.scalars(
            select(Determination)
            .where(
                Determination.rule_id.in_(list(RULES)),
                Determination.application_id.is_not(None),
                Determination.fti.is_(False),
            )
            .order_by(Determination.created_at.desc(), Determination.id)
        ).all()
        latest: dict[tuple[Any, ...], Determination] = {}
        for row in rows:
            latest.setdefault((row.application_id, row.person_id, row.rule_id, _month(row)), row)
        given = set(
            self.session.scalars(
                select(NoticeDelivery.determination_id).where(
                    NoticeDelivery.determination_id.in_([r.id for r in latest.values()]),
                    # Not the decision's own notice: the notice that its period ends (#45).
                    NoticeDelivery.kind.not_in(NOT_A_DECISIONS),
                )
            )
        )
        changes = SnapChanges(self.session)
        found: list[NoticeTaskOut] = []
        for row in latest.values():
            if row.id in given:
                continue
            kind = RULES[row.rule_id]
            # Not decided, SNAP has a notice of what is missing until its first decision
            # (snap-clock.md), and Medicaid only one that asks for something. The days to answer
            # it start with the notice, so it is listed until one was given.
            if row.outcome not in DECIDED:
                due = not changes.decided_before(row) if kind == "snap" else still_to_ask(row)
                if not due:
                    continue
            read.rows.append(row)
            found.append(
                NoticeTaskOut(
                    determination_id=row.id,
                    application_id=cast(uuid.UUID, row.application_id),
                    kind=kind,
                    person_id=row.person_id,
                    month=_month(row),
                    outcome=row.outcome,
                    decided_at=row.created_at,
                    demo=row.demo,
                )
            )
        read.people.update(t.person_id for t in found)
        return sorted(found, key=lambda t: (t.decided_at, str(t.determination_id)))

    # -- months owed before an application (#45) ------------------------------------------------

    def _restorations(self, read: _Read) -> list[RestoreTaskOut]:
        """SNAP approvals that say the household's new period should have begun before the month
        of application (``restored_from``, 273.14(e)(3)), for each application and month owed
        the earliest such approval, while no restoration check is recorded for that month."""
        rows = self.session.scalars(
            select(Determination)
            .where(
                Determination.rule_id == snap_eligibility.id,
                Determination.application_id.is_not(None),
                Determination.outcome == Outcome.PASS,
                Determination.public_input["restored_from"].astext.is_not(None),
            )
            .order_by(Determination.created_at, Determination.id)
        ).all()
        owed: dict[tuple[uuid.UUID, date], Determination] = {}
        for row in rows:
            begun = date.fromisoformat(row.input_snapshot["restored_from"])
            applied = date.fromisoformat(row.dates["application_date"])
            if begun < applied.replace(day=1):
                key = (cast(uuid.UUID, row.application_id), begun.replace(day=1))
                owed.setdefault(key, row)
        if not owed:
            return []
        checked = {
            (r.application_id, r.benefit_month)
            for r in self.session.scalars(
                select(RestorationRecord).where(
                    RestorationRecord.application_id.in_([a for a, _ in owed])
                )
            )
        }
        found: list[RestoreTaskOut] = []
        for (application_id, month), row in owed.items():
            if (application_id, month) in checked:
                continue
            application = self.session.get(Application, application_id)
            assert application is not None  # noqa: S101 (a determination names one on record)
            read.rows.extend([application, row])
            found.append(
                RestoreTaskOut(
                    application_id=application_id,
                    kind="snap",
                    person_id=application.applicant_person_id,
                    determination_id=row.id,
                    month=month,
                    decided_at=row.created_at,
                    demo=row.demo,
                )
            )
        read.people.update(t.person_id for t in found)
        return found

    # -- changes to decide ---------------------------------------------------------------------

    def _changes(self, read: _Read) -> list[ChangeTaskOut]:
        """Applications approved by their latest decision, about whose people something was
        recorded, corrected or ended since that decision read the evidence."""
        rows = self.session.scalars(
            select(Determination)
            .where(
                Determination.rule_id.in_(list(RULES)),
                Determination.application_id.is_not(None),
            )
            .order_by(Determination.created_at.desc(), Determination.id)
        ).all()
        latest: dict[uuid.UUID, Determination] = {}
        for row in rows:
            latest.setdefault(cast(uuid.UUID, row.application_id), row)
        found: list[ChangeTaskOut] = []
        for application_id, row in latest.items():
            if row.outcome is not Outcome.PASS:
                continue
            people = self._people(application_id)
            changed = list(self._changed_since(people, row.evidence_as_of))
            if not changed:
                continue
            application = self.session.get(Application, application_id)
            assert application is not None  # noqa: S101 (a determination names one on record)
            read.rows.extend([application, row, *changed])
            found.append(
                ChangeTaskOut(
                    application_id=application_id,
                    kind=RULES[row.rule_id],
                    person_id=application.applicant_person_id,
                    determination_id=row.id,
                    decided_at=row.created_at,
                    changed_at=max(_when(c, row.evidence_as_of) for c in changed),
                    changes=len({c.fact_id for c in changed}),  # records, not versions
                )
            )
        read.people.update(t.person_id for t in found)
        return sorted(found, key=lambda t: (t.changed_at, str(t.application_id)))

    def _people(self, application_id: uuid.UUID) -> list[uuid.UUID]:
        listed = select(ApplicationPerson.person_id).where(
            ApplicationPerson.application_id == application_id
        )
        joined = select(SnapJoined.person_id).where(SnapJoined.application_id == application_id)
        return list(self.session.scalars(listed.union(joined)))

    def _changed_since(
        self, people: Sequence[uuid.UUID], since: datetime
    ) -> Iterable[EvidenceBase]:
        """Rows about these people recorded, or closed, after ``since``."""

        def after(model: Any) -> ColumnElement[bool]:
            period = model.recorded_period
            return or_(func.lower(period) > since, func.upper(period) > since)

        for model in _evidence_models():
            where = [model.person_id.in_(people), after(model)]
            if model is PersonFact:
                where.append(PersonFact.fact_type_code.not_in(list(NOT_A_CHANGE)))
            yield from self.session.scalars(select(model).where(*where))
        either = or_(Relationship.from_person_id.in_(people), Relationship.to_person_id.in_(people))
        yield from self.session.scalars(select(Relationship).where(either, after(Relationship)))
        owned = select(ResourceOwnership.resource_id).where(ResourceOwnership.person_id.in_(people))
        yield from self.session.scalars(
            select(ResourceValuation).where(
                ResourceValuation.resource_id.in_(owned), after(ResourceValuation)
            )
        )

    # -- renewals due ---------------------------------------------------------------------------

    def _renewals(self, read: _Read) -> list[RenewalTaskOut]:
        """Open cases whose renewal is due within their program's own renewal-notice lead time
        (#45, ADR 0008), and SNAP cases whose notice of expiration can be given or is overdue, the
        soonest due first."""
        today = SnapClock(self.session).today()
        cases = CaseService(self.session)
        params = parameter_set(self.session, allow_drafts=get_settings().demo_mode)
        waiting = RenewalsDue(self.session)
        found: list[RenewalTaskOut] = []
        for program, parameter_id in RENEWAL_NOTICE_DAYS.items():
            try:
                lead = int(params.get(parameter_id, today).number())
            except ParameterError:
                continue  # not on record, or not reviewed outside DEMO MODE: say nothing of it
            for case in cases.due_for_renewal(program, today + timedelta(days=lead)):
                if waiting.last_day(case, today) is None:
                    continue  # its coverage ended sooner, or the renewal is decided
                due = cast(date, case.renewal_due_date)  # due_for_renewal filters non-null
                application_id = cases.latest_application(case.id, case.case_head_person_id)
                read.rows.append(case)
                found.append(
                    RenewalTaskOut(
                        case_id=case.id,
                        program=case.program,
                        kind=self._renewal_kind(case),
                        person_id=case.case_head_person_id,
                        renewal_due_date=due,
                        application_id=application_id,
                    )
                )
        found.extend(self._recertifications(read, cases, params, today))
        read.people.update(t.person_id for t in found)
        return sorted(found, key=lambda t: (t.renewal_due_date, str(t.case_id)))

    def _recertifications(
        self, read: _Read, cases: CaseService, params: ParameterSet, today: date
    ) -> list[RenewalTaskOut]:
        """SNAP cases whose certification period ends soon enough for the notice of expiration
        to be given, from the first day of the next-to-last month on (273.14(b)(1)(i)), with the
        day it was given if it was. ``renewal_due_date`` is the period's last day."""
        try:
            figure = params.get("snap.certification.expiration_notice", today)
        except ParameterError:
            return []  # not on record, or not reviewed outside DEMO MODE
        ahead = int(figure.number("months_before_last_month"))
        # Window open by today: the period's last month begins at most ``ahead`` months from now.
        until = add_months(today.replace(day=1), ahead + 1) - timedelta(days=1)
        notices = NoticeService(self.session)
        waiting = RenewalsDue(self.session)
        found = []
        for case in cases.due_for_renewal(Program.SNAP, until):
            if waiting.last_day(case, today) is None:
                continue  # not certified until then any more, or the period is over
            due = cast(date, case.renewal_due_date)
            application_id = cases.latest_application(case.id, case.case_head_person_id)
            given = notices.expirations_given(application_id) if application_id else []
            read.rows.append(case)
            read.rows.extend(given)
            found.append(
                RenewalTaskOut(
                    case_id=case.id,
                    program=case.program,
                    kind="snap",
                    person_id=case.case_head_person_id,
                    renewal_due_date=due,
                    application_id=application_id,
                    expiration_notice_given_on=max((g.given_on for g in given), default=None),
                )
            )
        return found

    def _reminders(self, read: _Read) -> list[ReminderTaskOut]:
        """Open SNAP cases certified as migrant or seasonal farmworkers whose reminder letter is
        sent this month (RICR 1.13.1(A)(1)(e)), while none is recorded as given for the period."""
        today = SnapClock(self.session).today()
        cases = CaseService(self.session)
        notices = NoticeService(self.session)
        found: list[ReminderTaskOut] = []
        for case in cases.due_for_renewal(Program.SNAP, date.max):
            application_id = cases.latest_application(case.id, case.case_head_person_id)
            if application_id is None:
                continue
            try:
                _, row, _, (first, last), due = notices.reminder_due(application_id, today)
            except NoNoticeError:
                continue  # not certified today, not as farmworkers, or no figures on record
            if not first <= today <= last:
                continue
            given = notices.migrant_reminders_given(application_id)
            if any(first <= g.given_on <= last for g in given):
                continue
            read.rows.extend([case, row])
            found.append(
                ReminderTaskOut(
                    application_id=application_id,
                    kind="snap",
                    person_id=case.case_head_person_id,
                    case_id=case.id,
                    due=due,
                )
            )
        read.people.update(t.person_id for t in found)
        return sorted(found, key=lambda t: (t.due, str(t.case_id)))

    # -- fair hearings (#47) --------------------------------------------------------------------

    def _hearings(self, read: _Read) -> list[HearingTaskOut]:
        """Hearings to schedule, to decide, whose reversal or modification still waits for the
        worker's new decision, or whose household was not told how it ended: those decided first,
        then the soonest to decide by."""
        found: list[HearingTaskOut] = []
        service = HearingService(self.session)
        told = exists().where(
            HearingNotice.hearing_decision_id == HearingDecision.id,
            HearingNotice.representative_lineage_id.is_(None),
        )
        # Someone has, or had, a representative: only then can a copy still be owed.
        represented = exists().where(
            PersonFact.fact_type_code == REPRESENTATIVE,
            PersonFact.person_id.in_([HearingRequest.person_id, Application.applicant_person_id]),
        )
        rows = self.session.execute(
            select(HearingRequest, HearingDecision)
            .join(Application, Application.id == HearingRequest.application_id)
            .outerjoin(
                HearingDecision,
                (HearingDecision.hearing_request_id == HearingRequest.id) & stands(),
            )
            .where(
                or_(
                    HearingDecision.id.is_(None),
                    HearingDecision.redecide_month.is_not(None),
                    ~told,
                    represented,
                ),
            )
            .order_by(HearingRequest.requested_on, HearingRequest.id)
        ).all()
        for hearing, decision in rows:
            schedule = deadline = None
            about: HearingSchedule | HearingDecision | None = decision
            if decision is None:
                about = schedule = service.latest_schedule(hearing.id, conferences=False)
            notice = service.told(hearing, about) if about is not None else None
            owed = notice is not None and not notice.complete
            step: Literal["schedule", "decide", "redecide", "notice"]
            if decision is None:
                step = "decide" if schedule else "schedule"
            elif decision.redecide_month and not self._redecided(hearing, decision):
                step = "redecide"
            elif owed:
                step = "notice"
            else:
                continue
            appealed = self.session.get(Determination, hearing.determination_id)
            assert appealed is not None  # noqa: S101 (a request names one on record)
            read.rows.extend([hearing, appealed, *([about] if about is not None else [])])
            if decision is None:
                deadline = hearing_deadline(self.session, hearing)
                read.rows.extend(deadline.delays)
            found.append(
                HearingTaskOut(
                    application_id=hearing.application_id,
                    kind=_hearing_kind(hearing.program, appealed.rule_id),
                    person_id=hearing.person_id,
                    hearing_id=hearing.id,
                    step=step,
                    requested_on=hearing.requested_on,
                    expedited=hearing.expedited,
                    scheduled_for=schedule.scheduled_for if schedule else None,
                    decide_by=deadline.decide_by if deadline else None,
                    on_hold=deadline.on_hold if deadline else False,
                    redecide_month=decision.redecide_month if step == "redecide" else None,
                    notice_due=owed,
                    notice_by=notice.by if notice is not None and owed else None,
                    demo=appealed.demo,
                )
            )
        read.people.update(t.person_id for t in found)
        order = {"redecide": 0, "notice": 1}
        return sorted(
            found,
            key=lambda t: (order.get(t.step, 2), t.decide_by or date.max, t.requested_on),
        )

    def _redecided(self, hearing: HearingRequest, decision: HearingDecision) -> bool:
        """Whether the month the hearing officer named was decided again since. Medicaid decides
        each person on their own; SNAP the household."""
        since = self.session.scalars(
            select(Determination).where(
                Determination.application_id == decision.redecide_application_id,
                Determination.rule_id.in_(list(RULES)),
                Determination.outcome.in_(DECIDED),
                Determination.created_at > decision.created_at,
            )
        ).all()
        them = PersonService(self.session).records_of(hearing.person_id)
        return any(
            _month(row) == decision.redecide_month
            and (hearing.program is Program.SNAP or row.person_id in them)
            for row in since
        )

    def _renewal_kind(self, case: Case) -> ApplicationKind | None:
        """Which worker's page shows it. EAD and LTSS share one case
        (``Program.NON_MAGI_MEDICAID``): told apart by the group its live segment is in, or
        not at all if it somehow has none or more than one. Any segment ever granted, not just one
        covering the renewal date: the period due for renewal ends exactly on it, exclusive (the
        same reason ``SsiEligibility._renewal`` looks from ``date.min``)."""
        if case.program is Program.MSP:
            return "msp"
        if case.program is Program.MAGI_MEDICAID:
            return "magi"
        if case.program is not Program.NON_MAGI_MEDICAID:
            return None
        segments = DeterminationService(self.session).current(
            case.case_head_person_id, case.program, Range(date.min, None, bounds="[)")
        )
        groups = {s.eligibility_group for s in segments if s.eligibility_group in _EAD_LTSS}
        return _EAD_LTSS[next(iter(groups))] if len(groups) == 1 else None

    def _names(self, people: set[uuid.UUID]) -> dict[uuid.UUID, PersonName]:
        if not people:
            return {}
        return {
            n.person_id: n
            for n in PersonService(self.session).names.as_of(
                SnapClock(self.session).today(),
                where=(PersonName.person_id.in_(people),),
                name_use=NameUse.LEGAL,
            )
        }


def _hearing_kind(program: Program, rule_id: str) -> ApplicationKind:
    """Which worker's pages show the decision appealed: EAD and LTSS share a program, and are told
    apart by the rule that decided."""
    kinds: dict[Program, ApplicationKind] = {
        Program.SNAP: "snap",
        Program.MSP: "msp",
        Program.MAGI_MEDICAID: "magi",
    }
    return kinds.get(program) or ("ltss" if rule_id.startswith("ltss.") else "ead")


def _when(row: Any, since: datetime) -> datetime:
    """When a row changed what was on record after ``since``: recorded, or else closed."""
    period = row.recorded_period
    if period.lower is not None and period.lower > since:
        return cast(datetime, period.lower)
    return cast(datetime, period.upper)
