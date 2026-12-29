"""Give the notice of a stored determination (#114): docs/architecture/snap-notice.md."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.config import get_settings
from app.models.determinations import Determination
from app.models.facts import PersonFact
from app.models.notices import DeliveryMethod, NoticeDelivery
from app.models.person import NameUse, PersonName
from app.notices import Language, in_force, versions
from app.notices.medicaid import KINDS as MEDICAID_KINDS
from app.notices.medicaid import PROGRAMS, MedicaidNotice
from app.notices.snap import KINDS, RHODE_ISLAND, Change, Contacts, SnapNotice, decided_on
from app.notices.snap_expiration import SnapExpirationNotice, esap, window
from app.notices.snap_missed_interview import SnapMissedInterviewNotice
from app.notices.snap_reminder import SnapReminderNotice
from app.params import ParameterError, ParameterSet, UnreviewedParameterError
from app.rules import Outcome
from app.rules.programs.magi.community_engagement import ASKED, DUE
from app.rules.programs.medicaid.death import DECEASED
from app.rules.programs.medicaid.renewal import ASKED as RENEWAL_ASKED
from app.rules.programs.medicaid.renewal import RESPOND_BY
from app.rules.programs.snap.certification import add_months
from app.rules.programs.snap.eligibility import snap_eligibility
from app.schemas.notice import (
    EXPIRATION,
    MIGRANT_REMINDER,
    MISSED_INTERVIEW,
    NOT_A_DECISIONS,
    CopyOut,
    NoticeOut,
)
from app.services.audit import audit_rows
from app.services.determinations import conclusions
from app.services.medicaid_changes import MedicaidChanges
from app.services.medicaid_changes import NoChangeError as MedicaidNoChangeError
from app.services.parameters import parameter_set
from app.services.person import PersonService
from app.services.representatives import Designation, Representatives
from app.services.snap_applications import EvidenceReader, SnapApplicationService
from app.services.snap_changes import NoChangeError as SnapNoChangeError
from app.services.snap_changes import SnapChanges
from app.services.snap_clock import SnapClock, deny_for_interview_from

# Read at startup, so that a broken or missing file stops the deployment and not a notice.
SNAP_WORDING = versions("snap")
MEDICAID_WORDING = versions("medicaid")


def asks(row: Determination) -> bool:
    """Whether the notice of a Medicaid decision asks for something: it is the notice of
    noncompliance with community engagement (42 CFR 435.558(a)(1)), or a renewal form
    (435.916(a)(3), #45)."""
    found = conclusions(row)
    return bool(found.get(ASKED)) or bool(found.get(RENEWAL_ASKED))


def still_to_ask(row: Determination) -> bool:
    """Whether it asks for something no notice given before asked for. Once one was given, the
    decision has the day to answer by. One decision can ask for both, each with its own day."""
    found = conclusions(row)
    pairs = ((ASKED, DUE), (RENEWAL_ASKED, RESPOND_BY))
    return any(found.get(asked) and by not in found for asked, by in pairs)


class NoNoticeError(Exception):
    """There is no notice of this determination to give."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class DeliveryError(Exception):
    """A notice cannot be recorded as given with the date asked for."""


@dataclass(frozen=True)
class Notice:
    out: NoticeOut
    names: list[PersonName]  # the records that the names in it come from
    change: Change | None  # what it changes, when the application was approved before
    # The designations of authorized representatives it names, for the audit log (#42).
    designations: list[PersonFact] = field(default_factory=list)


@dataclass(frozen=True)
class Expiration:
    """The notice that a SNAP certification period ends, and what it rests on (#45)."""

    notice: Notice
    row: Determination  # the decision that stands for the period
    end: date  # the last day of the period
    window: tuple[date, date]  # from when, and until when, it may be given (273.14(b)(1)(i))


@dataclass(frozen=True)
class MigrantReminder:
    """The mid-certification reminder letter of a migrant or seasonal farmworker household, and
    what it rests on (#45)."""

    notice: Notice
    row: Determination  # the decision that stands for the period
    end: date  # the last day of the period
    window: tuple[date, date]  # the month it is given in (RICR 1.13.1(A)(1)(e))
    due: date  # the day it is sent on or about


@dataclass(frozen=True)
class MissedInterviewNotice:
    """The notice of missed interview, and what it rests on (#45)."""

    notice: Notice
    row: Determination  # the application's latest decision, which waits for the interview
    missed_on: date  # the interview the household missed


class NoticeService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.people = PersonService(session)
        self.changes = SnapChanges(session)
        self.medicaid_changes = MedicaidChanges(session)

    def copies_due(self, row: Determination) -> list[Designation]:
        """The authorized representatives who get a copy of this decision's notice: those of the
        person it is about, for Medicaid, who may receive notices, on the day it is dated
        (42 CFR 435.923(b)(3), (4)). SNAP's rule gives its representatives none (7 CFR 273.2(n)).
        Designations recorded later than the household's notice was first given don't count."""
        if row.rule_id not in PROGRAMS:
            return []
        # As on record when the household was first given its notice, once it was: who has to
        # have it before a change takes effect is then settled, so it happens once.
        first = self.session.scalar(
            select(func.min(NoticeDelivery.created_at)).where(
                NoticeDelivery.determination_id == row.id,
                NoticeDelivery.representative_lineage_id.is_(None),
                NoticeDelivery.kind != EXPIRATION,
            )
        )
        found = Representatives(self.session).in_force({row.person_id}, decided_on(row), first)
        return [d for d in found if d.value.gets_notices]

    def notice(
        self, row: Determination, language: Language, representative: uuid.UUID | None = None
    ) -> Notice:
        """The notice of a determination, the same each time it is asked for, and whom to call
        now; or, with ``representative``, the copy for that authorized representative. Raises
        ``NoNoticeError`` when there is none to give."""
        due = self.copies_due(row)
        copy_for = next((d for d in due if d.row.lineage_id == representative), None)
        if representative is not None and copy_for is None:
            raise NoNoticeError(
                "not_a_representative",
                "Nobody with this designation gets a copy of this notice",
            )
        written = self._notice(row, language, copy_for)
        copies = [
            CopyOut(
                representative=d.row.lineage_id,
                name=d.value.name,
                organization=d.value.organization,
            )
            for d in due
        ]
        out = written.out.model_copy(update={"copies": copies})
        return Notice(out, written.names, written.change, [d.row for d in due])

    def _notice(
        self, row: Determination, language: Language, copy_for: Designation | None
    ) -> Notice:
        if row.fti:  # a printed notice must not repeat federal tax information (IRS Pub 1075)
            raise NoNoticeError(
                "uses_federal_tax_information",
                "This decision used federal tax information, which a notice may not repeat",
            )
        if row.rule_id in PROGRAMS and row.application_id is not None:
            # Not decided, a decision has a notice only when it asks for something.
            if row.outcome not in MEDICAID_KINDS and not asks(row):
                raise NoNoticeError("not_decided", "The application is not decided yet")

            def medicaid(names: dict[str, str], params: ParameterSet, contacts: Contacts) -> Any:
                wording = in_force(MEDICAID_WORDING, decided_on(row))
                change = self.medicaid_changes.change(row, params)
                base = self.medicaid_changes.baseline(row)
                renewed = base.determination if base is not None and base.renewal else None
                written = MedicaidNotice(
                    row,
                    names,
                    params,
                    wording,
                    language,
                    change,
                    renewed=renewed,
                    representative=_representative(copy_for) if copy_for else None,
                )
                return written.out(contacts), change

            return self._written(row, medicaid)
        if row.rule_id != snap_eligibility.id or row.application_id is None:
            raise NoNoticeError(
                "not_a_snap_decision", "Only the decision on an application has a notice"
            )
        # An application that is not decided yet has a notice of what is missing (#159). Not a
        # later month of one that was approved or denied.
        pending = row.outcome not in KINDS
        if pending and self.changes.decided_before(row):
            raise NoNoticeError("not_decided", "The application is not decided yet")

        def snap(names: dict[str, str], params: ParameterSet, contacts: Contacts) -> Any:
            written = SnapNotice(
                row,
                names,
                params,
                in_force(SNAP_WORDING, decided_on(row)),
                language,
                None if pending else self.changes.change(row, params),
            )
            return written.out(contacts), written.change

        return self._written(row, snap)

    def _written(
        self,
        row: Determination,
        write: Callable[[dict[str, str], ParameterSet, Contacts], tuple[NoticeOut, Change | None]],
        params: ParameterSet | None = None,
    ) -> Notice:
        """A notice that ``write`` writes with everyone's name, the figures held when the
        decision was made (or ``params``), and whom to call now."""
        settings = get_settings()
        if row.demo and not settings.demo_mode:
            raise NoNoticeError(
                "parameters_not_reviewed",
                "This was decided in DEMO MODE, with policy figures that nobody had reviewed",
            )
        names = self._names(row)
        params = params or parameter_set(
            self.session, as_of=row.params_as_of, allow_drafts=settings.demo_mode
        )
        contacts = Contacts(
            office_phone=settings.notice_office_phone,
            legal_aid_name=settings.notice_legal_aid_name,
            legal_aid_phone=settings.notice_legal_aid_phone,
            office_address=settings.notice_office_address,
        )
        try:
            out, change = write({str(n.person_id): _full(n) for n in names}, params, contacts)
        except (SnapNoChangeError, MedicaidNoChangeError) as exc:
            raise NoNoticeError(exc.code, str(exc)) from exc
        except UnreviewedParameterError as exc:
            raise NoNoticeError(
                "parameters_not_reviewed",
                "A person has to review the policy figures in the notice first",
            ) from exc
        except ParameterError as exc:
            raise NoNoticeError(
                "parameters_missing",
                "A policy figure in the notice was not on record when this was decided",
            ) from exc
        return Notice(out, names, change)

    def record_given(
        self,
        row: Determination,
        language: Language,
        method: DeliveryMethod,
        given_on: date | None = None,
        representative: uuid.UUID | None = None,
    ) -> NoticeDelivery:
        """Record that the household was given this notice, in this language, on ``given_on``
        (today in Rhode Island by default), and how; or, with ``representative``, that the copy
        for that authorized representative was (#42). Rendering it first makes sure there is a
        notice to give (otherwise ``NoNoticeError``) and pins the wording version that went out,
        so what was given stays reproducible even after the words change. The whole household is
        named in the audit log. Append-only: a giving is never changed or undone.

        A decision that reduces or ends benefits takes effect with this, on the day the notice
        names, once the household and every representative who gets a copy were given it: a copy
        is part of the notice (42 CFR 435.923(b)(3)), so the change waits for the last of them,
        and each has to come early enough. It has to be about the latest decision on the
        application."""
        if row.application_id is not None and not self.changes.lock(row.application_id):
            raise NoNoticeError(
                "already_being_decided", "The application is being decided right now. Try again."
            )
        written = self.notice(row, language, representative)
        out = written.out
        now = self.session.scalar(select(func.now()))
        assert now is not None  # noqa: S101 (the database clock is never null)
        today = now.astimezone(RHODE_ISLAND).date()
        given = given_on or today
        if given > today:
            raise DeliveryError("a notice cannot be recorded as given in the future")
        if given < decided_on(row):
            raise DeliveryError("a notice cannot be given before the decision was made")
        medicaid = row.rule_id in PROGRAMS
        if out.kind in ("pending", "renewal"):
            # It gives the household its days from the day it is dated, and asks for what is
            # missing now (RICR 1.3.8(B)(1)(c); a renewal form, 42 CFR 435.916(a)(3)(i)(B)).
            if given > decided_on(row):
                raise DeliveryError(
                    "this notice gives the household its time to answer from the day it is "
                    "dated. Decide again for a notice dated today"
                )
            if self.changes.any_later(row, same_person=medicaid):
                raise NoNoticeError(
                    "decided_again",
                    "The application was decided again after this. Give the notice of the latest "
                    "decision.",
                )
        # Giving it once more, or in the other language, changes nothing; nor does the household's
        # or a representative's before every one of them has it.
        due = {None, *(c.representative for c in out.copies)}
        given_to = {d.representative_lineage_id for d in self.deliveries(row.id)}
        complete_before = due <= given_to
        complete_now = due <= given_to | {representative}
        change = written.change if out.waits and not complete_before else None
        if change:
            changes: MedicaidChanges | SnapChanges = (
                self.medicaid_changes if medicaid else self.changes
            )
            if not changes.is_latest(row):
                raise NoNoticeError(
                    "decided_again",
                    "The application was decided again after this. Give the notice of the latest "
                    "decision.",
                )
            # The household can ask that benefits go on until the day before they change.
            notice_days = timedelta(days=changes.notice_days(row))
            # A confirmed death needs none: the notice may come by the date of action (42 CFR
            # 431.213(a), #52), so however late, it is never too late.
            no_advance_notice = medicaid and DECEASED in row.reason_codes
            if not no_advance_notice and given + notice_days >= change.effective:
                raise DeliveryError(
                    "it is too late to give this notice: the household needs "
                    f"{notice_days.days} days before its benefits change. Decide again for a "
                    "notice with a later date"
                )
        record = NoticeDelivery(
            determination_id=row.id,
            person_id=row.person_id,
            other_person_ids=list(row.other_person_ids),
            language=language.value,
            wording_version=out.wording_version,
            kind=out.kind,
            method=method,
            given_on=given,
            effective_on=out.effective_on,
            created_by=current_context().actor_id,
            representative_lineage_id=representative,
        )
        self.session.add(record)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [record])
        if change and complete_now:
            if medicaid:
                self.medicaid_changes.take_effect(row, change)
            else:
                self.changes.take_effect(row, change.effective, change.end)
        return record

    # -- the notice that a SNAP certification period ends (#45) -------------------------------

    def expiration(
        self, application_id: uuid.UUID, language: Language, on: date | None = None
    ) -> Expiration:
        """The notice of expiration of the certification period that the decisions on a SNAP
        application give the household ``on`` (today in Rhode Island by default), dated that day
        (7 CFR 273.14(b)(1); RICR 1.7(C)). Raises ``ApplicationNotFoundError``, or
        ``NoNoticeError`` when the household is not certified that day, or was certified for one
        or two months: then its approval was the notice (273.14(b)(1)(i))."""
        on, row, end = self._certified(application_id, on)
        settings = get_settings()
        if int(conclusions(row).get("certification_months", 0)) <= 2:
            raise NoNoticeError(
                "given_with_approval",
                "A household certified for one or two months was told when its period ends with "
                "its approval",
            )
        params = parameter_set(self.session, allow_drafts=settings.demo_mode)

        def snap(names: dict[str, str], params: ParameterSet, contacts: Contacts) -> Any:
            wording = in_force(SNAP_WORDING, on)
            written = SnapExpirationNotice(
                row,
                names,
                params,
                wording,
                language,
                end=end,
                dated=on,
                address=contacts.office_address,
            )
            return written.out(contacts), None

        notice = self._written(row, snap, params)
        try:
            given = window(params, end, on, esap=esap(row))
        except ParameterError as exc:
            raise NoNoticeError(
                "parameters_missing", "When this notice may be given is not on record"
            ) from exc
        return Expiration(notice, row, end, given)

    def _certified(self, application_id: uuid.UUID, on: date | None) -> tuple[date, Any, date]:
        """The day (today in Rhode Island by default), and the approval that stands for a SNAP
        application that day with the last day of its period. Raises
        ``ApplicationNotFoundError``, or ``NoNoticeError`` with ``not_certified``."""
        SnapApplicationService(self.session).get(application_id)
        now = self.session.scalar(select(func.now()))
        assert now is not None  # noqa: S101 (the database clock is never null)
        on = on or now.astimezone(RHODE_ISLAND).date()
        for demo in (False, True) if get_settings().demo_mode else (False,):
            found = self.changes.standing_on(application_id, snap_eligibility.id, demo, on, now)
            if found and found.row.outcome is Outcome.PASS and on <= found.end:
                return on, found.row, found.end
        raise NoNoticeError(
            "not_certified", "The household is not certified on that day: no period ends"
        )

    # -- the migrant reminder letter (#45) -------------------------------------------------------

    def migrant_reminder(
        self, application_id: uuid.UUID, language: Language, on: date | None = None
    ) -> MigrantReminder:
        """The mid-certification reminder letter of a household certified as migrant or seasonal
        farmworkers, dated ``on`` (today in Rhode Island by default; RICR 1.7(C)(3),
        1.13.1(A)(1)(e)): it reminds the household to report changes. Raises
        ``ApplicationNotFoundError``, or ``NoNoticeError`` with ``not_certified``,
        ``not_migrant`` or ``parameters_missing``."""
        on, row, end, sent_in, due = self.reminder_due(application_id, on)
        params = parameter_set(self.session, allow_drafts=get_settings().demo_mode)

        def snap(names: dict[str, str], params: ParameterSet, contacts: Contacts) -> Any:
            written = SnapReminderNotice(
                row, names, params, in_force(SNAP_WORDING, on), language, end=end, dated=on
            )
            return written.out(contacts), None

        notice = self._written(row, snap, params)
        return MigrantReminder(notice, row, end, sent_in, due)

    def reminder_due(
        self, application_id: uuid.UUID, on: date | None = None
    ) -> tuple[date, Determination, date, tuple[date, date], date]:
        """When a migrant or seasonal farmworker household's reminder letter is sent, as known
        ``on`` (today by default): that day, the decision that stands for the period, its last
        day, the month the letter is given in and the day it is sent on or about. Raises as
        ``migrant_reminder`` does."""
        on, row, end = self._certified(application_id, on)
        found = conclusions(row)
        if found.get("certification_type") != "migrant":
            raise NoNoticeError(
                "not_migrant",
                "Only a household certified as migrant or seasonal farmworkers gets the reminder",
            )
        params = parameter_set(self.session, allow_drafts=get_settings().demo_mode)
        try:
            figure = params.get("snap.certification.migrant_reminder", on)
        except ParameterError as exc:
            raise NoNoticeError(
                "parameters_missing", "When the reminder letter is sent is not on record"
            ) from exc
        start = date.fromisoformat(found["certification_start"])
        month = add_months(start, int(figure.number("certification_month")) - 1)
        sent_in = (month, add_months(month, 1) - timedelta(days=1))
        due = month.replace(day=int(figure.number("day")))

        return on, row, end, sent_in, due

    def record_migrant_reminder_given(
        self,
        application_id: uuid.UUID,
        language: Language,
        method: DeliveryMethod,
        given_on: date | None = None,
    ) -> NoticeDelivery:
        """Record that the household was given its reminder letter on ``given_on`` (today in
        Rhode Island by default): only in the month it is sent in, never in the future.
        Append-only, and recorded against the decision that sets the period."""
        today = self._today()
        given = given_on or today
        if given > today:
            raise DeliveryError("a notice cannot be recorded as given in the future")
        found = self.migrant_reminder(application_id, language, given)
        first, last = found.window
        if not first <= given <= last:
            raise DeliveryError(
                f"the reminder letter is given from {first:%B %-d, %Y} through {last:%B %-d, %Y} "
                "(218-RICR-20-00-1 section 1.13.1(A)(1)(e))"
            )
        return self._given(found.row, found.notice.out, language, method, given, MIGRANT_REMINDER)

    def migrant_reminders_given(self, application_id: uuid.UUID) -> list[NoticeDelivery]:
        """Every record of a reminder letter given for this application, earliest first."""
        return self._kind_given(application_id, MIGRANT_REMINDER)

    def _today(self) -> date:
        now: datetime | None = self.session.scalar(select(func.now()))
        assert now is not None  # noqa: S101 (the database clock is never null)
        return now.astimezone(RHODE_ISLAND).date()

    def _given(
        self,
        row: Determination,
        out: Any,
        language: Language,
        method: DeliveryMethod,
        given: date,
        kind: str,
    ) -> NoticeDelivery:
        record = NoticeDelivery(
            determination_id=row.id,
            person_id=row.person_id,
            other_person_ids=list(row.other_person_ids),
            language=language.value,
            wording_version=out.wording_version,
            kind=kind,
            method=method,
            given_on=given,
            effective_on=None,
            created_by=current_context().actor_id,
        )
        self.session.add(record)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [record])
        return record

    def _kind_given(self, application_id: uuid.UUID, kind: str) -> list[NoticeDelivery]:
        return list(
            self.session.scalars(
                select(NoticeDelivery)
                .join(Determination, Determination.id == NoticeDelivery.determination_id)
                .where(
                    Determination.application_id == application_id,
                    NoticeDelivery.kind == kind,
                )
                .order_by(NoticeDelivery.given_on, NoticeDelivery.created_at)
            )
        )

    def record_expiration_given(
        self,
        application_id: uuid.UUID,
        language: Language,
        method: DeliveryMethod,
        given_on: date | None = None,
    ) -> NoticeDelivery:
        """Record that the household was given the notice that its certification period ends,
        on ``given_on`` (today in Rhode Island by default): only within the days 273.14(b)(1)(i)
        allows, from the first day of the next-to-last month of the period until its last month
        begins. Append-only, and recorded against the decision that sets the period."""
        if not self.changes.lock(application_id):
            raise NoNoticeError(
                "already_being_decided", "The application is being decided right now. Try again."
            )
        now = self.session.scalar(select(func.now()))
        assert now is not None  # noqa: S101 (the database clock is never null)
        today = now.astimezone(RHODE_ISLAND).date()
        given = given_on or today
        if given > today:
            raise DeliveryError("a notice cannot be recorded as given in the future")
        found = self.expiration(application_id, language, given)
        first, last = found.window
        if not first <= given <= last:
            raise DeliveryError(
                f"the notice that the certification period ends on {found.end:%B %-d, %Y} is "
                f"given from {first:%B %-d, %Y} through {last:%B %-d, %Y} (7 CFR 273.14(b)(1)(i))"
            )
        out, row = found.notice.out, found.row
        record = NoticeDelivery(
            determination_id=row.id,
            person_id=row.person_id,
            other_person_ids=list(row.other_person_ids),
            language=language.value,
            wording_version=out.wording_version,
            kind=EXPIRATION,
            method=method,
            given_on=given,
            effective_on=None,
            created_by=current_context().actor_id,
        )
        self.session.add(record)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [record])
        return record

    def expirations_given(self, application_id: uuid.UUID) -> list[NoticeDelivery]:
        """Every record of a notice of expiration given for this application, earliest first."""
        return list(
            self.session.scalars(
                select(NoticeDelivery)
                .join(Determination, Determination.id == NoticeDelivery.determination_id)
                .where(
                    Determination.application_id == application_id,
                    NoticeDelivery.kind == EXPIRATION,
                )
                .order_by(NoticeDelivery.given_on, NoticeDelivery.created_at)
            )
        )

    # -- the notice of missed interview (#45) ------------------------------------------------------

    def missed_interview(
        self, application_id: uuid.UUID, language: Language, on: date | None = None
    ) -> MissedInterviewNotice:
        """The notice that the household missed its interview and that setting a new time is its
        to do, dated ``on`` (today in Rhode Island by default; 7 CFR 273.2(e)(3), 273.14(b)(3)(iii);
        RICR 1.3.4(A)(1)). It says from when the application can be denied if the household does
        not get in touch, as the clock would have it once the notice is given that day. Raises
        ``ApplicationNotFoundError``, or ``NoNoticeError`` with ``already_decided``,
        ``no_missed_interview`` (none missed since the last one held, or none needed) or
        ``parameters_missing``."""
        application, _ = SnapApplicationService(self.session).get(application_id)
        clocks = SnapClock(self.session)
        try:
            clock = clocks.clock(application)
            _, within, deny_after = clocks.days(application.application_date)
        except ParameterError as exc:
            raise NoNoticeError(
                "parameters_missing", "The days to decide the application are not on record"
            ) from exc
        if clock.decided:
            raise NoNoticeError("already_decided", "The application was decided already")
        gone, row = clock.missed_interview, clock.latest
        if gone is None or row is None:
            raise NoNoticeError(
                "no_missed_interview",
                "No interview was missed since the last one held, or none is needed",
            )
        on = on or clock.today
        day_60 = application.application_date + timedelta(days=deny_after)
        due = on + timedelta(days=within)
        deny_on = deny_for_interview_from(due, day_60)
        applying_again = row.input_snapshot.get("recertifies") is not None
        # The month of application is at stake only if its days end before day 30.
        day_30 = clock.decide_by if due < clock.decide_by and not applying_again else None
        params = parameter_set(self.session, allow_drafts=get_settings().demo_mode)

        def snap(names: dict[str, str], params: ParameterSet, contacts: Contacts) -> Any:
            written = SnapMissedInterviewNotice(
                row,
                names,
                params,
                in_force(SNAP_WORDING, on),
                language,
                missed_on=gone.missed_on,
                dated=on,
                due=due,
                deny_on=deny_on,
                day_30=day_30,
            )
            return written.out(contacts), None

        return MissedInterviewNotice(self._written(row, snap, params), row, gone.missed_on)

    def record_missed_interview_given(
        self,
        application_id: uuid.UUID,
        language: Language,
        method: DeliveryMethod,
        given_on: date | None = None,
    ) -> NoticeDelivery:
        """Record that the household was given the notice of missed interview, on ``given_on``
        (today in Rhode Island by default): on or after the day of the interview it missed, never
        in the future. Append-only, and recorded against the application's latest decision; the
        clock reads it (``SnapClock``)."""
        if not self.changes.lock(application_id):
            raise NoNoticeError(
                "already_being_decided", "The application is being decided right now. Try again."
            )
        now = self.session.scalar(select(func.now()))
        assert now is not None  # noqa: S101 (the database clock is never null)
        today = now.astimezone(RHODE_ISLAND).date()
        given = given_on or today
        if given > today:
            raise DeliveryError("a notice cannot be recorded as given in the future")
        found = self.missed_interview(application_id, language, given)
        if given < found.missed_on:
            raise DeliveryError(
                f"the notice of missed interview is given on or after the interview missed on "
                f"{found.missed_on:%B %-d, %Y}"
            )
        out, row = found.notice.out, found.row
        record = NoticeDelivery(
            determination_id=row.id,
            person_id=row.person_id,
            other_person_ids=list(row.other_person_ids),
            language=language.value,
            wording_version=out.wording_version,
            kind=MISSED_INTERVIEW,
            method=method,
            given_on=given,
            effective_on=None,
            created_by=current_context().actor_id,
        )
        self.session.add(record)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [record])
        return record

    def missed_interviews_given(self, application_id: uuid.UUID) -> list[NoticeDelivery]:
        """Every record of a notice of missed interview given for this application, earliest
        first."""
        return list(
            self.session.scalars(
                select(NoticeDelivery)
                .join(Determination, Determination.id == NoticeDelivery.determination_id)
                .where(
                    Determination.application_id == application_id,
                    NoticeDelivery.kind == MISSED_INTERVIEW,
                )
                .order_by(NoticeDelivery.given_on, NoticeDelivery.created_at)
            )
        )

    def deliveries(self, determination_id: uuid.UUID) -> list[NoticeDelivery]:
        """Every record of this determination's notice being given, earliest first. Not the
        notice that its certification period ends (``expirations_given``)."""
        return list(
            self.session.scalars(
                select(NoticeDelivery)
                .where(
                    NoticeDelivery.determination_id == determination_id,
                    NoticeDelivery.kind.not_in(NOT_A_DECISIONS),
                )
                .order_by(NoticeDelivery.given_on, NoticeDelivery.created_at)
            )
        )

    def _names(self, row: Determination) -> list[PersonName]:
        """Everyone's legal name on the day of the decision, as known when its evidence was
        read."""
        people = {p: str(p) for p in (row.person_id, *row.other_person_ids)}
        evidence = EvidenceReader(decided_on(row), row.evidence_as_of, people)
        names = evidence.by_person(self.people.names, name_use=NameUse.LEGAL)
        if names.keys() != people.keys():
            raise NoNoticeError("name_missing", "Someone on the application has no name on record")
        return list(names.values())


def _full(name: PersonName) -> str:
    parts = (name.given_name, name.middle_name, name.family_name, name.suffix)
    return " ".join(part for part in parts if part)


__all__ = ["DeliveryError", "NoNoticeError", "Notice", "NoticeService"]


def _representative(designation: Designation) -> str:
    """How a copy names whom it is for: the representative, and their organization if any."""
    value = designation.value
    return ", ".join(filter(None, [value.name, value.organization]))
