"""Why a deadline was missed, when the law excuses it (#367): docs/architecture/delays.md.

A worker records the reason for a delay in deciding a Medicaid application or a fair hearing, with
its dates, as the fact ``deadline_delay`` about the person it concerns, or about the applicant
when it is ``everyone``'s. The law asks for this in
the record of the case (42 CFR 435.912(f), 431.244(f)(4)(ii)). Each kind of deadline has its own
closed list of reasons, so one the law doesn't name can't be recorded.

Two excuses are never recorded here, because they are worked out from what is on record: a delay
the household caused in a SNAP application (``app/services/snap_delay.py``), and the days someone
has to answer a notice of noncompliance with community engagement (42 CFR 435.912(e)(3)).

A delay changes no decision. The compliance report and FNS-366B read it to tell an excused delay
from a late one.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource
from app.facts.types import DEADLINE_DELAY
from app.models.application import Application, ApplicationPerson
from app.models.facts import PersonFact
from app.models.hearings import HearingRequest, HearingSchedule
from app.notices.snap import RHODE_ISLAND
from app.rules import Program
from app.services.evidence import EvidenceRepository, Provenance
from app.services.facts import PersonFactService
from app.services.hearings import MEDICAID_PROGRAMS

Deadline = Literal["medicaid_application", "medicaid_hearing", "snap_hearing"]
Reason = Literal[
    "applicant_action",
    "physician_action",
    "delay_requested",
    "appellant_action",
    "postponement",
    "emergency",
]
# What the law excuses, by the deadline it excuses, with its citation.
EXCUSES: dict[Deadline, dict[Reason, str]] = {
    "medicaid_application": {
        "applicant_action": "42 CFR 435.912(e)(1)",
        "physician_action": "42 CFR 435.912(e)(1)",
        "emergency": "42 CFR 435.912(e)(2)",
    },
    "medicaid_hearing": {
        "delay_requested": "42 CFR 431.244(f)(4)(i)(A)",
        "appellant_action": "42 CFR 431.244(f)(4)(i)(A)",
        "emergency": "42 CFR 431.244(f)(4)(i)(B)",
    },
    "snap_hearing": {
        "postponement": "7 CFR 273.15(c)(4); 210-RICR-10-05-2 section 2.3.1(E)(1)(b)",
    },
}
# A hearing put off to another day: both days can be ahead.
PUT_OFF: frozenset[Reason] = frozenset({"delay_requested", "postponement"})


class DelayRefusedError(Exception):
    """This delay can't be recorded: ``code`` says why."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class DelayNotFoundError(LookupError):
    """There is no such application, or no such delay on record for it."""


@dataclass(frozen=True)
class Subject:
    """What was late: an application, or a hearing about one, and whom a delay can concern."""

    deadline: Deadline
    application_id: uuid.UUID
    hearing_request_id: uuid.UUID | None
    began_on: date  # the day the time limit runs from
    person_id: uuid.UUID  # the applicant, or who asked for the hearing
    people: tuple[uuid.UUID, ...]


class Delays:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.facts = PersonFactService(session)

    def of_application(self, application_id: uuid.UUID) -> Subject:
        """A Medicaid application, and everyone on it. A SNAP application's delays are worked
        out, never recorded."""
        application = self.session.get(Application, application_id)
        if application is None or application.program is Program.SNAP:
            raise DelayNotFoundError(f"no Medicaid application {application_id}")
        people = self.session.scalars(
            select(ApplicationPerson.person_id).where(
                ApplicationPerson.application_id == application_id
            )
        )
        return Subject(
            "medicaid_application",
            application_id,
            None,
            application.application_date,
            application.applicant_person_id,
            tuple(people),
        )

    def of_hearing(self, hearing: HearingRequest) -> Subject:
        medicaid = hearing.program in MEDICAID_PROGRAMS
        return Subject(
            "medicaid_hearing" if medicaid else "snap_hearing",
            hearing.application_id,
            hearing.id,
            hearing.requested_on,
            hearing.person_id,
            (hearing.person_id,),
        )

    def on_record(self, subject: Subject) -> list[PersonFact]:
        """The delays on record, the earliest first."""
        said = PersonFact.attributes
        hearing = said["hearing_request_id"].astext
        rows = self.session.scalars(
            select(PersonFact)
            .where(
                PersonFact.fact_type_code == DEADLINE_DELAY,
                said["application_id"].astext == str(subject.application_id),
                hearing.is_(None)
                if subject.hearing_request_id is None
                else hearing == str(subject.hearing_request_id),
                func.upper_inf(PersonFact.recorded_period),
            )
            .order_by(said["began_on"].astext, func.lower(PersonFact.recorded_period))
        )
        return list(rows)

    def record(
        self,
        subject: Subject,
        reason: Reason,
        began_on: date,
        ended_on: date | None = None,
        person_id: uuid.UUID | None = None,
    ) -> PersonFact:
        """Record a delay about ``person_id``, or, when left out, about everyone applying."""
        if reason not in EXCUSES[subject.deadline]:
            raise DelayRefusedError(
                "reason_not_allowed", "the law does not excuse this deadline for that reason"
            )
        if person_id is not None and person_id not in subject.people:
            raise DelayRefusedError("not_about_person", "this person is not on it")
        self._check_days(subject, reason, began_on, ended_on)
        if reason == "postponement":
            self._check_postponement(subject, began_on, ended_on)
        said = {
            "application_id": str(subject.application_id),
            "hearing_request_id": _text(subject.hearing_request_id),
            "reason": reason,
            "everyone": person_id is None and subject.hearing_request_id is None,
            "began_on": began_on.isoformat(),
            "ended_on": _text(ended_on),
        }
        about = person_id or subject.person_id
        return self.facts.record(about, DEADLINE_DELAY, said, _worker(), began_on)

    def end(self, subject: Subject, delay_id: uuid.UUID, ended_on: date) -> PersonFact:
        """Record the day an open delay ended."""
        row = self._find(subject, delay_id)
        said: dict[str, Any] = dict(row.attributes)
        if said.get("ended_on"):
            raise DelayRefusedError("already_ended", "this delay already has its last day")
        self._check_days(subject, said["reason"], date.fromisoformat(said["began_on"]), ended_on)
        return self.facts.correct(row.fact_id, said | {"ended_on": ended_on.isoformat()}, _worker())

    def retract(self, subject: Subject, delay_id: uuid.UUID) -> None:
        """The delay was recorded in error. What was believed stays in its history."""
        row = self._find(subject, delay_id)
        EvidenceRepository(self.session, PersonFact).retract(row.fact_id, _worker())

    def _find(self, subject: Subject, delay_id: uuid.UUID) -> PersonFact:
        for row in self.on_record(subject):
            if row.fact_id == delay_id:
                return row
        raise DelayNotFoundError(f"no delay {delay_id} on record here")

    def _check_days(
        self, subject: Subject, reason: Reason, began_on: date, ended_on: date | None
    ) -> None:
        if began_on < subject.began_on:
            raise DelayRefusedError("before_start", "the time limit had not begun yet")
        if ended_on is not None and ended_on <= began_on:
            raise DelayRefusedError("ends_before_it_begins", "a delay ends after it begins")
        if reason not in PUT_OFF and max(began_on, ended_on or began_on) > _today():
            raise DelayRefusedError("future_date", "a delay is recorded once it happened")

    def _check_postponement(self, subject: Subject, began_on: date, ended_on: date | None) -> None:
        """A SNAP household's one postponement, from the day the hearing was set for to the day it
        was put off to (210-RICR-10-05-2 section 2.3.1(E)(1)(b))."""
        if ended_on is None:
            raise DelayRefusedError("new_day_needed", "say the day the hearing was put off to")
        # Two at once would each see none on record: the second waits for the first.
        key = func.hashtextextended(f"postponement:{subject.hearing_request_id}", 0)
        self.session.scalar(select(func.pg_advisory_xact_lock(key)))
        if self.on_record(subject):
            raise DelayRefusedError(
                "already_postponed", "a SNAP household may have one postponement"
            )
        set_for = [
            moment.astimezone(RHODE_ISLAND).date()
            for moment in self.session.scalars(
                select(HearingSchedule.scheduled_for).where(
                    HearingSchedule.hearing_request_id == subject.hearing_request_id,
                    HearingSchedule.adjustment_conference.is_(False),
                )
            )
        ]
        if set_for and began_on not in set_for:
            raise DelayRefusedError("not_scheduled", "the hearing was not set for that day")


def _text(value: object | None) -> str | None:
    return None if value is None else str(value)


def _today() -> date:
    return datetime.now(RHODE_ISLAND).date()


def _worker() -> Provenance:
    return Provenance(source=EvidenceSource.CASEWORKER, reported_on=_today())


__all__ = [
    "EXCUSES",
    "Deadline",
    "DelayNotFoundError",
    "DelayRefusedError",
    "Delays",
    "Reason",
    "Subject",
]
