"""The plain facts every report counts from, as known at a moment (ADR 0012).

``Records`` is the one place that says which decisions count:

- **never a demo**: what was decided in DEMO MODE was never real (demo-mode.md). An application
  with only demo decisions counts as not decided;
- **only what was recorded by ``as_of``**, so that a past report can be counted again;
- **people through merges**: two records of one person are one person.

It reads ids, dates, outcomes and reason codes, never a name or an amount, and holds nothing from
the ``fti`` schema.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from functools import cached_property
from itertools import batched
from typing import Any

from sqlalchemy import Uuid, cast, exists, func, select
from sqlalchemy.orm import Session

from app.facts.types import DEADLINE_DELAY, INFORMATION_REQUEST, RENEWAL_CHECK
from app.models.application import Application, ApplicationPerson
from app.models.determinations import Determination, DeterminationReport, EligibilitySegment
from app.models.facts import FactTypeRecord, PersonFact
from app.models.hearings import (
    HearingDecision,
    HearingOutcome,
    HearingReopening,
    HearingRequest,
    HearingSchedule,
    ReopeningReason,
)
from app.models.notices import NoticeDelivery
from app.models.online_application import ApplicationSignature
from app.models.person import Person, PersonDemographic
from app.notices.snap import RHODE_ISLAND
from app.rules import Outcome, Program
from app.rules.programs.abd.ead_application import ead_application
from app.rules.programs.ltss.eligibility import ltss_application
from app.rules.programs.magi.application import magi_application
from app.rules.programs.magi.community_engagement import ASKED
from app.rules.programs.msp.application import msp_application
from app.rules.programs.snap.eligibility import snap_eligibility
from app.schemas.notice import NOT_A_DECISIONS
from app.schemas.reports import ReportedProgram
from app.services.determinations import REPORTED
from app.services.medicaid_renewals import RENEWAL
from app.services.snap_interviews import CODE as INTERVIEW

# The rule that decides each kind of application. No other determination is counted.
RULES: dict[str, ReportedProgram] = {
    snap_eligibility.id: "snap",
    msp_application.id: "msp",
    ead_application.id: "ead",
    ltss_application.id: "ltss",
    magi_application.id: "magi",
}
KINDS: tuple[ReportedProgram, ...] = ("snap", "magi", "ead", "ltss", "msp")
PROGRAM_KIND: dict[Program, ReportedProgram] = {
    Program.SNAP: "snap",
    Program.MAGI_MEDICAID: "magi",
    Program.MSP: "msp",
}
MEDICAID = (Program.MAGI_MEDICAID, Program.NON_MAGI_MEDICAID, Program.MSP)
LTSS_ANSWERS = "ltss_answers"
# What electronic checks found, for whichever program asked.
FOUND = ("income_data", "benefit_data", "asset_data", "status_check")
ON_THE_MERITS = (HearingOutcome.UPHELD, HearingOutcome.REVERSED, HearingOutcome.MODIFIED)
ONE_DAY = timedelta(days=1)
AT_ONCE = 5000  # decisions read in one statement


def day_of(moment: datetime) -> date:
    """The day in Rhode Island."""
    return moment.astimezone(RHODE_ISLAND).date()


def end_of(day: date) -> datetime:
    """The moment a day in Rhode Island is over."""
    return datetime.combine(day + ONE_DAY, time(), RHODE_ISLAND)


@dataclass(frozen=True)
class Filed:
    """An application. ``filing``: the same for applications filed together (#42). ``online``: the
    applicant filed it themself, and signed it, online."""

    id: uuid.UUID
    filing: uuid.UUID
    kind: ReportedProgram
    filed_on: date
    applicant: uuid.UUID
    online: bool


@dataclass(frozen=True)
class Late:
    """Something a SNAP household was asked for and had not given in time, by its own fault, and
    the day it came, if it did (``app/services/snap_delay.py``)."""

    fact: str
    given_on: date | None


@dataclass(frozen=True)
class Delay:
    """A delay the law excuses, as recorded (#367). ``person``: None for everyone applying."""

    person: uuid.UUID | None
    began: date
    ended: date | None


@dataclass(frozen=True)
class Asked:
    """Something asked for to decide an application, and the day it came, if it did (#366).
    ``person``: None for everyone applying."""

    person: uuid.UUID | None
    asked: date
    received: date | None


@dataclass(frozen=True)
class Decision:
    """A real determination on an application. ``month``: what it decides. ``recertifies``: the
    last day of the SNAP certification period it recertifies. ``late``: why a SNAP application
    waited, when that was the household's delay."""

    id: uuid.UUID
    application: Filed
    person: uuid.UUID
    program: Program
    month: date
    outcome: Outcome
    reason_codes: tuple[str, ...]
    decided_at: datetime
    fti: bool
    recertifies: date | None
    late: tuple[Late, ...] = ()

    @property
    def decided_on(self) -> date:
        return day_of(self.decided_at)

    @property
    def final(self) -> bool:
        return self.outcome in (Outcome.PASS, Outcome.FAIL)

    @property
    def passed(self) -> bool:
        return self.outcome is Outcome.PASS

    @property
    def days(self) -> int:
        """From filing to this decision."""
        return (self.decided_on - self.application.filed_on).days


@dataclass(frozen=True)
class Period:
    """An eligibility segment as it was recorded: ``[start, end)``, on record from ``since``
    until ``closed``. ``cut``: a later decision set its end, not its term."""

    person: uuid.UUID
    program: Program
    start: date
    end: date | None
    determination: uuid.UUID
    application: Filed | None
    cut: bool
    since: datetime
    closed: datetime | None

    def covers(self, day: date) -> bool:
        return self.start <= day and (self.end is None or day < self.end)

    def standing(self, at: datetime) -> bool:
        """On record at that moment (one recorded by then)."""
        return self.closed is None or self.closed > at


@dataclass(frozen=True)
class Delivery:
    """A notice given about a real decision. ``representative``: a copy for one, not the
    household's own. ``effective_on``: from when it says that benefits change."""

    decision: Decision
    kind: str
    given_on: date
    effective_on: date | None
    representative: uuid.UUID | None


@dataclass(frozen=True)
class Hearing:
    """A request for a fair hearing on a real decision. ``held_on``: for one decided on the
    merits, the day it was last scheduled for, or the day decided when no day was recorded.
    ``counts_from``: the day its time limit runs from, later than the request once a SNAP household
    asked for a withdrawn one back (7 CFR 273.15(j)(2)). A hearing reopened after its decision
    counts once, by the decision that stands."""

    kind: ReportedProgram
    requested_on: date
    counts_from: date
    expedited: bool
    outcome: HearingOutcome | None
    decided_on: date | None
    held_on: date | None
    delays: tuple[Delay, ...]


@dataclass(frozen=True)
class Due:
    """A renewal: the period of ``person`` that ends as ``month`` begins, which the determination
    ``granted`` gave, and the first final decision on that month, if there is one."""

    person: uuid.UUID
    program: Program
    kind: ReportedProgram
    month: date
    decision: Decision | None
    granted: uuid.UUID

    @property
    def last_day(self) -> date:
        return self.month - ONE_DAY


@dataclass(frozen=True)
class Begun:
    """When a renewal was initiated: ``first``, the day of its first check or decision on record.
    ``perhaps``: earlier days of checks that may have been for it, made before it was recorded
    which renewal a check was for (#365)."""

    first: date | None
    perhaps: tuple[date, ...]

    @property
    def days(self) -> set[date | None]:
        """Every day it may have been initiated; None for not at all."""
        return {self.first, *self.perhaps}

    def by(self, day: date) -> bool | None:
        """Whether it was by the end of ``day``; None when that isn't known."""
        if self.first is not None and self.first <= day:
            return True
        return None if any(d <= day for d in self.perhaps) else False


class Records:
    def __init__(self, session: Session, as_of: datetime) -> None:
        self.session = session
        self.as_of = as_of

    # -- what is read ---------------------------------------------------------------------------

    @cached_property
    def _merged(self) -> dict[uuid.UUID, uuid.UUID]:
        rows = self.session.execute(
            select(Person.id, Person.merged_into_person_id).where(
                Person.merged_into_person_id.is_not(None)
            )
        )
        return {duplicate: survivor for duplicate, survivor in rows if survivor is not None}

    def person(self, record: uuid.UUID) -> uuid.UUID:
        """The person a record is about, through merges (as they stand now: a merge changes the
        record in place, so a past count can change with one)."""
        while record in self._merged:
            record = self._merged[record]
        return record

    @cached_property
    def applications(self) -> dict[uuid.UUID, Filed]:
        # EAD and LTSS are one program. LTSS answers recorded with an application, for someone on
        # it, tell them apart: its ``created_at`` is the recorded time of what it reported.
        ltss = (
            select(ApplicationPerson.id)
            .join(PersonFact, PersonFact.person_id == ApplicationPerson.person_id)
            .where(
                ApplicationPerson.application_id == Application.id,
                PersonFact.fact_type_code == LTSS_ANSWERS,
                func.lower(PersonFact.recorded_period) == Application.created_at,
            )
            .exists()
        )
        online = exists().where(ApplicationSignature.filing_id == Application.filing_id)
        rows = self.session.execute(
            select(
                Application.id,
                Application.filing_id,
                Application.program,
                Application.application_date,
                Application.applicant_person_id,
                ltss,
                online,
            ).where(Application.created_at <= self.as_of)
        ).all()
        return {
            i: Filed(
                id=i,
                filing=filing or i,
                kind=PROGRAM_KIND.get(program) or ("ltss" if is_ltss else "ead"),
                filed_on=filed_on,
                applicant=self.person(applicant),
                online=signed,
            )
            for i, filing, program, filed_on, applicant, is_ltss, signed in rows
        }

    @cached_property
    def decisions(self) -> list[Decision]:
        """Every real determination on an application, final or not, oldest first."""
        d, r = Determination, DeterminationReport
        rows = self.session.execute(
            select(
                d.id,
                d.application_id,
                d.person_id,
                d.program,
                d.dates["benefit_month"].astext,
                d.outcome,
                d.reason_codes,
                d.created_at,
                d.fti,
                r.recertifies,
                r.late,
            )
            .join(r, r.determination_id == d.id)
            .where(
                d.rule_id.in_(list(RULES)),
                d.application_id.is_not(None),
                func.cardinality(d.draft_parameters) == 0,
                d.created_at <= self.as_of,
            )
            .order_by(d.created_at, d.params_as_of, d.id)
        ).all()
        return [
            Decision(
                id=i,
                application=self.applications[application],
                person=self.person(person),
                program=program,
                month=date.fromisoformat(month),
                outcome=outcome,
                reason_codes=tuple(codes),
                decided_at=made,
                fti=fti,
                recertifies=renews,
                late=tuple(
                    Late(n["fact"], date.fromisoformat(on) if (on := n["given_on"]) else None)
                    for n in late
                ),
            )
            for (
                i,
                application,
                person,
                program,
                month,
                outcome,
                codes,
                made,
                fti,
                renews,
                late,
            ) in rows
        ]

    @cached_property
    def final(self) -> list[Decision]:
        return [d for d in self.decisions if d.final]

    @cached_property
    def periods(self) -> list[Period]:
        """Every version of every period of eligibility recorded by ``as_of``. DEMO MODE grants
        none."""
        s = EligibilitySegment
        rows = self.session.execute(
            select(
                s.person_id,
                s.program,
                s.period,
                s.determination_id,
                Determination.application_id,
                s.ended_by_determination_id,
                s.recorded_period,
            )
            .join(Determination, Determination.id == s.determination_id)
            .where(func.lower(s.recorded_period) <= self.as_of)
        ).all()
        return [
            Period(
                person=self.person(person),
                program=program,
                start=period.lower,
                end=period.upper,
                determination=determination,
                application=self.applications.get(application) if application else None,
                cut=ended_by is not None,
                since=recorded.lower,
                closed=recorded.upper,
            )
            for person, program, period, determination, application, ended_by, recorded in rows
            if period.lower is not None and recorded.lower is not None
        ]

    @cached_property
    def standing(self) -> list[Period]:
        """The periods on record at ``as_of``."""
        return [p for p in self.periods if p.standing(self.as_of)]

    @cached_property
    def deliveries(self) -> list[Delivery]:
        """Every notice given about a real decision, oldest first."""
        n = NoticeDelivery
        rows = self.session.execute(
            select(
                n.determination_id, n.kind, n.given_on, n.effective_on, n.representative_lineage_id
            )
            .where(n.created_at <= self.as_of)
            .order_by(n.given_on, n.created_at)
        ).all()
        real = {d.id: d for d in self.decisions}
        return [
            Delivery(real[decision], kind, given_on, effective_on, representative)
            for decision, kind, given_on, effective_on, representative in rows
            if decision in real
        ]

    @cached_property
    def notices(self) -> dict[uuid.UUID, date]:
        """The day each decision's own notice was first given to the household, by decision.
        Neither a representative's copy nor a notice of something else counts."""
        found: dict[uuid.UUID, date] = {}
        for n in self.deliveries:
            if n.representative is None and n.kind not in NOT_A_DECISIONS:
                found.setdefault(n.decision.id, n.given_on)
        return found

    @cached_property
    def ends(self) -> dict[uuid.UUID, tuple[date, date]]:
        """By decision, the day the household was first given its notice of a reduction or an end,
        and the day that takes effect."""
        found: dict[uuid.UUID, tuple[date, date]] = {}
        for n in self.deliveries:
            if n.representative is None and n.effective_on is not None:
                found.setdefault(n.decision.id, (n.given_on, n.effective_on))
        return found

    @cached_property
    def hearings(self) -> list[Hearing]:
        """Every request for a hearing on a real decision. One on a demo decision is as unreal."""
        requests = self.session.execute(
            select(
                HearingRequest.id,
                HearingRequest.determination_id,
                HearingRequest.requested_on,
                HearingRequest.expedited,
                HearingDecision.outcome,
                HearingDecision.decided_on,
            )
            .outerjoin(
                HearingDecision,
                (HearingDecision.hearing_request_id == HearingRequest.id)
                & (HearingDecision.created_at <= self.as_of)
                & ~exists().where(
                    HearingReopening.hearing_decision_id == HearingDecision.id,
                    HearingReopening.created_at <= self.as_of,
                ),
            )
            .where(HearingRequest.created_at <= self.as_of)
        ).all()
        scheduled = {
            request: day_of(moment)  # the latest row recorded wins: it reschedules the others
            for request, moment in self.session.execute(
                select(HearingSchedule.hearing_request_id, HearingSchedule.scheduled_for)
                .where(
                    HearingSchedule.adjustment_conference.is_(False),
                    HearingSchedule.created_at <= self.as_of,
                )
                .order_by(HearingSchedule.created_at)
            )
        }
        again: dict[uuid.UUID, date] = {
            request: asked
            for request, asked in self.session.execute(
                select(HearingReopening.hearing_request_id, func.max(HearingReopening.asked_on))
                .where(
                    HearingReopening.reason == ReopeningReason.REINSTATED,
                    HearingReopening.created_at <= self.as_of,
                )
                .group_by(HearingReopening.hearing_request_id)
            )
        }
        kinds = {d.id: d.application.kind for d in self.decisions}
        return [
            Hearing(
                kind=kinds[about],
                requested_on=requested_on,
                counts_from=again.get(request, requested_on),
                expedited=expedited,
                outcome=outcome,
                decided_on=decided_on,
                held_on=scheduled.get(request, decided_on) if outcome in ON_THE_MERITS else None,
                delays=tuple(
                    d
                    for d in self._delays[(None, request)]
                    if d.began >= again.get(request, date.min)
                ),
            )
            for request, about, requested_on, expedited, outcome, decided_on in requests
            if about in kinds
        ]

    @cached_property
    def _delays(self) -> dict[tuple[uuid.UUID | None, uuid.UUID | None], list[Delay]]:
        """Every excused delay on record, by application or by hearing (#367)."""
        said = PersonFact.attributes
        rows = self.session.execute(
            select(PersonFact.person_id, said).where(
                PersonFact.fact_type_code == DEADLINE_DELAY,
                PersonFact.recorded_period.contains(self.as_of),
            )
        ).all()
        found: dict[tuple[uuid.UUID | None, uuid.UUID | None], list[Delay]] = defaultdict(list)
        for person, delay in rows:
            hearing = delay["hearing_request_id"]
            key = (
                (None, uuid.UUID(hearing))
                if hearing
                else (uuid.UUID(delay["application_id"]), None)
            )
            ended = delay["ended_on"]
            found[key].append(
                Delay(
                    person=None if delay["everyone"] else self.person(person),
                    began=date.fromisoformat(delay["began_on"]),
                    ended=date.fromisoformat(ended) if ended else None,
                )
            )
        return found

    def delays(self, application: uuid.UUID, person: uuid.UUID) -> list[Delay]:
        """The excused delays recorded in deciding the application for the person."""
        return [d for d in self._delays[(application, None)] if d.person in (None, person)]

    @cached_property
    def _asked(self) -> dict[uuid.UUID, list[Asked]]:
        said = PersonFact.attributes
        rows = self.session.execute(
            select(PersonFact.person_id, said).where(
                PersonFact.fact_type_code == INFORMATION_REQUEST,
                PersonFact.recorded_period.contains(self.as_of),
            )
        ).all()
        found: dict[uuid.UUID, list[Asked]] = defaultdict(list)
        for person, request in rows:
            received = request["received_on"]
            found[uuid.UUID(request["application_id"])].append(
                Asked(
                    person=None if request["everyone"] else self.person(person),
                    asked=date.fromisoformat(request["asked_on"]),
                    received=date.fromisoformat(received) if received else None,
                )
            )
        return found

    def asked(self, application: uuid.UUID, person: uuid.UUID) -> list[Asked]:
        """What was asked for to decide the application for the person (#366)."""
        return [a for a in self._asked[application] if a.person in (None, person)]

    @cached_property
    def noncompliance(self) -> dict[tuple[uuid.UUID, uuid.UUID], date]:
        """The day someone was first given a notice of noncompliance with community engagement on
        an application (42 CFR 435.558(a)), by application and person."""
        waits = [n for n in self.deliveries if n.representative is None and not n.decision.final]
        asked = self.concluded({n.decision.id: n.decision for n in waits}.values())
        found: dict[tuple[uuid.UUID, uuid.UUID], date] = {}
        for n in waits:
            if asked.get(n.decision.id, Concluded()).get(ASKED):
                found.setdefault((n.decision.application.id, n.decision.person), n.given_on)
        return found

    @cached_property
    def interviews(self) -> dict[uuid.UUID, list[tuple[date, str]]]:
        """What is on record of each SNAP application's interviews, by application, in the order
        of their days: ``held``, ``missed``, or ``contacted`` after one missed."""
        said = PersonFact.attributes
        rows = self.session.execute(
            select(said["application_id"].astext, said["on"].astext, said["outcome"].astext).where(
                PersonFact.fact_type_code == INTERVIEW,
                PersonFact.recorded_period.contains(self.as_of),
            )
        ).all()
        found: dict[uuid.UUID, list[tuple[date, str]]] = defaultdict(list)
        for application, on, outcome in rows:
            found[uuid.UUID(application)].append((date.fromisoformat(on), outcome))
        return {application: sorted(each) for application, each in found.items()}

    @cached_property
    def _renewal_checks(self) -> dict[tuple[uuid.UUID, Program, date], list[date]]:
        """The days a source was asked in order to renew each person's period (#365)."""
        said = PersonFact.attributes
        rows = self.session.execute(
            select(
                PersonFact.person_id,
                Application.program,
                said["month"].astext,
                said["asked_on"].astext,
            )
            .join(Application, Application.id == cast(said["application_id"].astext, Uuid))
            .where(
                PersonFact.fact_type_code == RENEWAL_CHECK,
                PersonFact.recorded_period.contains(self.as_of),
            )
        ).all()
        found: dict[tuple[uuid.UUID, Program, date], list[date]] = defaultdict(list)
        for person, program, month, on in rows:
            key = (self.person(person), program, date.fromisoformat(month))
            found[key].append(date.fromisoformat(on))
        return found

    @cached_property
    def _older_checks(self) -> dict[uuid.UUID, list[datetime]]:
        """The checks made about each person before it was recorded which renewal one was for:
        before that kind of record existed here."""
        since = self.session.scalar(
            select(func.min(FactTypeRecord.created_at)).where(FactTypeRecord.code == RENEWAL_CHECK)
        )
        recorded = func.lower(PersonFact.recorded_period)
        rows = self.session.execute(
            select(PersonFact.person_id, recorded).where(
                PersonFact.fact_type_code.in_(FOUND),
                recorded <= self.as_of,
                *([recorded < since] if since is not None else []),
            )
        ).all()
        found: dict[uuid.UUID, list[datetime]] = defaultdict(list)
        for person, moment in rows:
            found[self.person(person)].append(moment)
        return found

    @cached_property
    def _together(self) -> dict[uuid.UUID, set[uuid.UUID]]:
        """The people on each application."""
        found: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
        rows = self.session.execute(
            select(ApplicationPerson.application_id, ApplicationPerson.person_id)
        )
        for application, person in rows:
            found[application].add(self.person(person))
        return found

    def demos(self, since: date, until: date) -> int:
        """How many decisions made in the period were left out because they were demos."""
        found = self.session.scalar(
            select(func.count()).where(
                Determination.rule_id.in_(list(RULES)),
                Determination.application_id.is_not(None),
                func.cardinality(Determination.draft_parameters) > 0,
                Determination.created_at >= end_of(since - ONE_DAY),
                Determination.created_at < end_of(until),
                Determination.created_at <= self.as_of,
            )
        )
        return found or 0

    def concluded(self, decisions: Iterable[Decision]) -> dict[uuid.UUID, "Concluded"]:
        """What the rule concluded, by decision, as far as reports read it (``REPORTED``). Never
        for one that used federal tax information: a report may not read its trace."""
        return {
            i: Concluded(found)
            for i, found in self._of(decisions, DeterminationReport.concluded, DeterminationReport)
        }

    def traces(self, decisions: Iterable[Decision]) -> dict[uuid.UUID, dict[str, Any]]:
        """The whole trace, by decision, for what only its steps say. As large as they are."""
        return dict(self._of(decisions, Determination.public_trace))

    def _of(
        self, decisions: Iterable[Decision], what: Any, table: Any = Determination
    ) -> Iterator[tuple[uuid.UUID, Any]]:
        """``what`` of each decision without federal tax information, some at a time: PostgreSQL
        takes no more than 65,535 parameters in a statement."""
        key = table.determination_id if table is DeterminationReport else table.id
        ids = [d.id for d in decisions if not d.fti]
        for some in batched(ids, AT_ONCE, strict=False):
            rows = self.session.execute(select(key, what).where(key.in_(some)))
            yield from ((i, found) for i, found in rows)

    def born(self, people: set[uuid.UUID]) -> dict[uuid.UUID, date]:
        """Birth dates on record at ``as_of``, by person; the surviving record's own first."""
        d = PersonDemographic
        rows = self.session.execute(
            select(d.person_id, d.date_of_birth).where(d.recorded_period.contains(self.as_of))
        ).all()
        found: dict[uuid.UUID, date] = {}
        for record, birth in rows:
            person = self.person(record)
            if person in people and birth is not None and (person == record or person not in found):
                found[person] = birth
        return found

    # -- what follows from it -------------------------------------------------------------------

    @cached_property
    def at_application(self) -> list[Decision]:
        """The decision on each application, for each person applying: the first final one about
        the month of application or later. A decision on an earlier month (retroactive coverage)
        is part of it, and stands for it only while there is no other."""
        first: dict[tuple[uuid.UUID, uuid.UUID], Decision] = {}
        for d in self.final:
            key = (d.application.id, d.person)
            if key not in first or (_retroactive(first[key]) and not _retroactive(d)):
                first[key] = d
        return sorted(first.values(), key=lambda d: d.decided_at)

    @cached_property
    def dues(self) -> list[Due]:
        """Every renewal that came due or will: a period that ends, or ended, with its term."""
        found: dict[tuple[uuid.UUID, Program, date], tuple[ReportedProgram, uuid.UUID]] = {}
        for period in self.standing:
            if period.program is Program.SNAP or period.application is None:
                continue
            for month in self._terms(period):
                applied = period.application.filed_on.replace(day=1)
                # A month before the application, or filling a gap up to coverage someone
                # already had: nothing to renew.
                if month > applied and not self._followed(period, month):
                    key = (period.person, period.program, month)
                    found.setdefault(key, (period.application.kind, period.determination))
        decided: dict[tuple[uuid.UUID, Program, date], Decision] = {}
        for d in self.final:
            decided.setdefault((d.person, d.program, d.month), d)
        medicaid = [
            Due(person, program, kind, month, decided.get((person, program, month)), granted)
            for (person, program, month), (kind, granted) in found.items()
        ]
        return medicaid + self._recertifications()

    def _terms(self, period: Period) -> set[date]:
        """The month after ``period``'s term: its own end, or, when a decision at renewal could
        not take effect in time and it went on (``continue_until``), the end it had before."""
        if period.end is None:
            return set()
        if not period.cut:
            return {period.end}
        return {
            p.end
            for p in self._by_decision[(period.person, period.determination)]
            if not p.cut and p.end is not None and p.end < period.end
        }

    @cached_property
    def _by_decision(self) -> dict[tuple[uuid.UUID, uuid.UUID], list[Period]]:
        found: dict[tuple[uuid.UUID, uuid.UUID], list[Period]] = defaultdict(list)
        for p in self.periods:
            found[(p.person, p.determination)].append(p)
        return found

    @cached_property
    def _by_person(self) -> dict[tuple[uuid.UUID, Program], list[Period]]:
        found: dict[tuple[uuid.UUID, Program], list[Period]] = defaultdict(list)
        for p in self.periods:
            found[(p.person, p.program)].append(p)
        return found

    def _followed(self, period: Period, month: date) -> bool:
        """Whether another decision already covered ``month`` when ``period`` was recorded."""
        first = min(p.since for p in self._by_decision[(period.person, period.determination)])
        return any(
            p.covers(month)
            and p.determination != period.determination
            and p.since < first
            and p.standing(first)
            for p in self._by_person[(period.person, period.program)]
        )

    def _recertifications(self) -> list[Due]:
        """The end of each household's SNAP certification period, one per application."""
        ends: dict[uuid.UUID, Period] = {}
        for p in self.standing:
            if p.program is not Program.SNAP or p.application is None or p.end is None:
                continue
            last = ends.get(p.application.id)
            # Members can end apart: the household's period ends with the last of them.
            if last is None or (p.end, not p.cut) > (last.end, not last.cut):
                ends[p.application.id] = p
        decided: dict[tuple[uuid.UUID, date], Decision] = {}
        for d in self.final:
            if d.recertifies is not None:
                decided.setdefault((d.person, d.recertifies + ONE_DAY), d)
        return [
            Due(who, Program.SNAP, "snap", p.end, decided.get((who, p.end)), p.determination)
            for p in ends.values()
            if p.end is not None and p.application is not None and not p.cut
            for who in [p.application.applicant]
        ]

    def covered(self, day: date) -> dict[Program, set[uuid.UUID]]:
        """Who has Medicaid on ``day``, by program: a period on record covers it, or one that
        ended goes on because its renewal is not decided (42 CFR 435.930(b); the same rule as
        ``RenewalReader.goes_on``, as of any moment)."""
        found: dict[Program, set[uuid.UUID]] = {program: set() for program in MEDICAID}
        for p in self.standing:
            if p.program in found and p.covers(day):
                found[p.program].add(p.person)
        for due in self.dues:
            if due.program in found and due.month <= day and self._goes_on(due):
                found[due.program].add(due.person)
        return found

    def granted_from(self, due: Due, on: date) -> bool:
        """Whether a period recorded by the end of ``on`` covers the month a renewal is for."""
        moment = min(end_of(on), self.as_of)
        return any(
            p.covers(due.month) and p.since <= moment and p.standing(moment)
            for p in self._by_person[(due.person, due.program)]
        )

    def latest(self, due: Due, on: date) -> Decision | None:
        """The latest final decision of the month a renewal is for, made by the end of ``on``."""
        made = [
            d
            for d in self._of_month.get((due.person, due.program, due.month), [])
            if d.decided_on <= on
        ]
        return made[-1] if made else None

    @cached_property
    def _of_month(self) -> dict[tuple[uuid.UUID, Program, date], list[Decision]]:
        found: dict[tuple[uuid.UUID, Program, date], list[Decision]] = defaultdict(list)
        for d in self.final:
            found[(d.person, d.program, d.month)].append(d)
        return found

    def elsewhere(self, due: Due, on: date) -> bool:
        """Whether the person has another kind of Medicaid for the month a renewal is for, on
        record by the end of ``on``."""
        return any(
            self.granted_from(replace(due, program=p), on) for p in MEDICAID if p != due.program
        )

    def begun(self, due: Due) -> Begun:
        """When a renewal was initiated: by its first electronic check or its first decision,
        final or not, whichever came first (decision of 2026-12-24)."""
        granted = self._by_id.get(due.granted)
        key = (due.person, due.program, due.month)
        made = [
            d.decided_on
            for d in self._looked_at.get(key, [])
            if granted is None or d.decided_at > granted.decided_at
        ]
        first = min(made + self._renewal_checks.get(key, []), default=None)
        people = {due.person}
        if granted is not None:
            people |= self._together.get(granted.application.id, set())
        older = {
            day_of(moment)
            for person in people
            for moment in self._older_checks.get(person, [])
            if granted is None or moment > granted.decided_at
        }
        return Begun(first, tuple(sorted(d for d in older if first is None or d < first)))

    @cached_property
    def _by_id(self) -> dict[uuid.UUID, Decision]:
        return {d.id: d for d in self.decisions}

    @cached_property
    def _looked_at(self) -> dict[tuple[uuid.UUID, Program, date], list[Decision]]:
        """Every decision of each month, final or not."""
        found: dict[tuple[uuid.UUID, Program, date], list[Decision]] = defaultdict(list)
        for d in self.decisions:
            found[(d.person, d.program, d.month)].append(d)
        return found

    def forms(self, due: Due) -> list[date]:
        """The days the household was given a renewal form for a renewal."""
        return self._forms.get((due.person, due.program, due.month), [])

    @cached_property
    def _forms(self) -> dict[tuple[uuid.UUID, Program, date], list[date]]:
        found: dict[tuple[uuid.UUID, Program, date], list[date]] = defaultdict(list)
        for n in self.deliveries:
            if n.kind == RENEWAL and n.representative is None:
                found[(n.decision.person, n.decision.program, n.decision.month)].append(n.given_on)
        return found

    def _goes_on(self, due: Due) -> bool:
        if self.granted_from(due, day_of(self.as_of)):
            return False  # renewed, or it went on until a later day on record
        return (due.person, due.program, due.month) not in self._ended

    @cached_property
    def _ended(self) -> set[tuple[uuid.UUID, Program, date]]:
        """The months a decision failed whose notice the household was given."""
        return {
            (d.person, d.program, d.month)
            for d in self.final
            if d.outcome is Outcome.FAIL and d.id in self.notices
        }

    def waiting(self, on: date) -> list[Filed]:
        """The applications filed by the end of ``on`` that someone still waited on then: nobody
        on it was decided, or someone looked at has no final decision."""
        moment = end_of(on)
        looked_at: dict[uuid.UUID, dict[uuid.UUID, bool]] = defaultdict(dict)
        for d in self.decisions:
            if d.decided_at < moment:
                people = looked_at[d.application.id]
                people[d.person] = people.get(d.person, False) or d.final
        return [
            a
            for a in self.applications.values()
            if a.filed_on <= on and not (looked_at[a.id] and all(looked_at[a.id].values()))
        ]


class Concluded(dict[str, Any]):
    """What a rule concluded. Only what ``REPORTED`` names was kept for reports: asking for anything
    else is a mistake, never a None."""

    def get(self, key: str, default: Any = None) -> Any:
        if key not in REPORTED:
            raise KeyError(f"{key} is not kept for reports: add it to REPORTED")
        return super().get(key, default)

    def __getitem__(self, key: str) -> Any:
        if key not in REPORTED:
            raise KeyError(f"{key} is not kept for reports: add it to REPORTED")
        return super().__getitem__(key)


def _retroactive(d: Decision) -> bool:
    return d.month < d.application.filed_on.replace(day=1)


def within(decisions: Iterable[Decision], since: date, until: date) -> list[Decision]:
    """The decisions made from ``since`` to ``until``, days in Rhode Island."""
    return [d for d in decisions if since <= d.decided_on <= until]
