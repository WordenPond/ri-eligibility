"""What each worker did, and what is waiting (ADR 0011, #337): docs/architecture/worker-activity.md.

Activity is worked out from ``audit_event`` on every read, never stored: who created which
applications, decisions and notices given, who changed which evidence, and whose records they
opened. The days from filing to a first decision come from the applications and determinations
themselves. Waiting work is the task queues' (task-queues.md), statewide, since nothing is assigned
to anyone. Nothing here names a person or holds a value.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import and_, distinct, func, select, true
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.audit import ActorType, AuditAction, Outcome
from app.core.auth import STAFF_ROLES, Principal
from app.db.base import Base
from app.db.temporal import EvidenceBase
from app.models.application import Application
from app.models.audit import AuditEvent
from app.models.determinations import Determination
from app.models.staff import StaffMember
from app.notices.snap import RHODE_ISLAND
from app.rules import Outcome as Decided
from app.schemas.worker_activity import (
    EventOut,
    QueueOut,
    WorkerActivityOut,
    WorkerEventsOut,
    WorkerOut,
)
from app.services.task_queues import TaskQueues

# Design choices to keep each read small (ADR 0011), not policy figures.
DEFAULT_DAYS = 30
LONGEST_DAYS = 92
# The events of one page of a worker's actions.
PAGE = 200
# A sign-in's row is written again only when something changed, or after this long.
SEEN_AGAIN_AFTER = timedelta(days=1)

DECIDED = (Decided.PASS, Decided.FAIL)
OPENED = (AuditAction.READ, AuditAction.REVEAL)
CHANGED = (AuditAction.CREATE, AuditAction.UPDATE, AuditAction.DELETE)


class PeriodError(ValueError):
    """A period that ends before it starts, or is longer than ``LONGEST_DAYS``."""


def staff_roles(principal: Principal) -> list[str]:
    return sorted(r.value for r in principal.roles & STAFF_ROLES)


def seen(session: Session, principal: Principal) -> None:
    """Keep the sign-in's row up to date, if it holds a staff role. Writes only when the username
    or roles changed, or it was last seen more than ``SEEN_AGAIN_AFTER`` ago."""
    roles = staff_roles(principal)
    if not roles:
        return
    row = insert(StaffMember).values(
        id=uuid.uuid4(), actor_id=principal.subject, username=principal.username, roles=roles
    )
    stored = StaffMember.__table__.c
    session.execute(
        row.on_conflict_do_update(
            index_elements=[stored.actor_id],
            set_={
                "username": row.excluded.username,
                "roles": row.excluded.roles,
                "last_seen_at": func.now(),
            },
            where=(
                stored.username.is_distinct_from(row.excluded.username)
                | stored.roles.is_distinct_from(row.excluded.roles)
                | (stored.last_seen_at < func.now() - SEEN_AGAIN_AFTER)
            ),
        )
    )
    session.commit()


def period(since: date | None, until: date | None, today: date) -> tuple[date, date]:
    """The days asked for, by default the ``DEFAULT_DAYS`` up to today, both inclusive."""
    until = until or (since + timedelta(days=DEFAULT_DAYS - 1) if since else today)
    since = since or until - timedelta(days=DEFAULT_DAYS - 1)
    if since > until:
        raise PeriodError("since_after_until")
    if (until - since).days + 1 > LONGEST_DAYS:
        raise PeriodError("period_too_long")
    return since, until


def _evidence_tables() -> frozenset[str]:
    return frozenset(
        mapper.class_.__tablename__
        for mapper in Base.registry.mappers
        if issubclass(mapper.class_, EvidenceBase) and mapper.class_.__module__.startswith("app.")
    )


@dataclass
class _Counts:
    applications_filed: int = 0
    decisions_made: int = 0
    notices_given: int = 0
    records_changed: int = 0
    people_opened: int = 0


class StaffNotFoundError(LookupError):
    """No member of staff by that id."""


class WorkerActivity:
    def __init__(self, session: Session) -> None:
        self.session = session

    def events(
        self, staff_id: uuid.UUID, since: date, until: date, before: int | None = None
    ) -> tuple[WorkerEventsOut, list[AuditEvent]]:
        """One worker's actions in the period, newest first, ``PAGE`` at a time: every outcome,
        denials included, since that is what a supervisor reviews. Their own user actions only,
        never a batch job's."""
        staff = self.session.get(StaffMember, staff_id)
        if staff is None:
            raise StaffNotFoundError(staff_id)
        start = datetime.combine(since, time(), RHODE_ISLAND)
        end = datetime.combine(until + timedelta(days=1), time(), RHODE_ISLAND)
        query = (
            select(AuditEvent)
            .where(
                AuditEvent.actor_id == staff.actor_id,
                AuditEvent.actor_type == ActorType.USER,
                AuditEvent.occurred_at >= start,
                AuditEvent.occurred_at < end,
            )
            .order_by(AuditEvent.seq.desc())
            .limit(PAGE + 1)
        )
        if before is not None:
            query = query.where(AuditEvent.seq < before)
        rows = list(self.session.scalars(query))
        shown, more = rows[:PAGE], len(rows) > PAGE
        out = WorkerEventsOut(
            staff_id=staff.id,
            username=staff.username,
            since=since,
            until=until,
            events=[
                EventOut(
                    event_id=e.event_id,
                    seq=e.seq,
                    occurred_at=e.occurred_at,
                    action=e.action,
                    purpose=e.purpose,
                    reason=e.reason,
                    outcome=e.outcome,
                    resource_type=e.resource_type,
                    resource_ids=e.resource_ids,
                    subject_person_ids=e.subject_person_ids,
                    data_classes=e.data_classes,
                )
                for e in shown
            ],
            next_before=shown[-1].seq if more else None,
        )
        return out, shown

    def read(self, since: date, until: date) -> tuple[WorkerActivityOut, list[uuid.UUID]]:
        """The workload view, and the ``staff_member`` ids it shows (for the audit event)."""
        staff = self.session.scalars(
            select(StaffMember).order_by(StaffMember.username, StaffMember.actor_id)
        ).all()
        start = datetime.combine(since, time(), RHODE_ISLAND)
        end = datetime.combine(until + timedelta(days=1), time(), RHODE_ISLAND)
        actors = [s.actor_id for s in staff]
        within = and_(
            AuditEvent.occurred_at >= start,
            AuditEvent.occurred_at < end,
            AuditEvent.actor_id.in_(actors),
            AuditEvent.actor_type == ActorType.USER,
            AuditEvent.outcome == Outcome.SUCCESS,
        )
        counts = self._counts(within)
        days = self._days_to_decide(within)
        workers = []
        for s in staff:
            c = counts.get(s.actor_id, _Counts())
            mine = days.get(s.actor_id, [])
            workers.append(
                WorkerOut(
                    staff_id=s.id,
                    username=s.username,
                    roles=s.roles,
                    last_seen_at=s.last_seen_at,
                    applications_filed=c.applications_filed,
                    decisions_made=c.decisions_made,
                    notices_given=c.notices_given,
                    records_changed=c.records_changed,
                    people_opened=c.people_opened,
                    first_decisions=len(mine),
                    days_to_decide_average=round(sum(mine) / len(mine), 1) if mine else None,
                    days_to_decide_longest=max(mine) if mine else None,
                )
            )
        out = WorkerActivityOut(since=since, until=until, workers=workers, waiting=self._waiting())
        return out, [s.id for s in staff]

    def _counts(self, within: Any) -> dict[str, _Counts]:
        found: dict[str, _Counts] = defaultdict(_Counts)
        evidence = _evidence_tables()
        rows = self.session.execute(
            select(
                AuditEvent.actor_id,
                AuditEvent.action,
                AuditEvent.resource_type,
                func.sum(func.cardinality(AuditEvent.resource_ids)),
            )
            .where(within)
            .group_by(AuditEvent.actor_id, AuditEvent.action, AuditEvent.resource_type)
        ).all()
        for actor, action, table, n in rows:
            c = found[actor]
            if action == AuditAction.CREATE and table == "application":
                c.applications_filed += n
            elif action == AuditAction.CREATE and table == "determination":
                c.decisions_made += n
            elif action == AuditAction.CREATE and table == "notice_delivery":
                c.notices_given += n
            if action in CHANGED and table in evidence:
                c.records_changed += n
        person = (
            func.unnest(AuditEvent.subject_person_ids)
            .table_valued("pid")
            .render_derived(name="opened")
            .lateral()
        )
        opened = self.session.execute(
            select(AuditEvent.actor_id, func.count(distinct(person.c.pid)))
            .select_from(AuditEvent)
            .join(person, true())
            .where(within, AuditEvent.action.in_(OPENED))
            .group_by(AuditEvent.actor_id)
        ).all()
        for actor, n in opened:
            found[actor].people_opened = n
        return found

    def _days_to_decide(self, within: Any) -> dict[str, list[int]]:
        """For each worker, the days from filing to each first decision on an application that
        they made in the period: the first determination that approved or denied it."""
        made = (
            select(
                AuditEvent.actor_id,
                func.unnest(AuditEvent.resource_ids).label("determination_id"),
            )
            .where(
                within,
                AuditEvent.action == AuditAction.CREATE,
                AuditEvent.resource_type == "determination",
            )
            .subquery()
        )
        first = (
            select(
                Determination.application_id,
                func.min(Determination.created_at).label("decided_at"),
            )
            .where(Determination.outcome.in_(DECIDED), Determination.application_id.is_not(None))
            .group_by(Determination.application_id)
            .subquery()
        )
        rows = self.session.execute(
            select(
                made.c.actor_id,
                Application.id,
                Application.application_date,
                first.c.decided_at,
            )
            .distinct()
            .join(Determination, Determination.id == made.c.determination_id)
            .join(
                first,
                and_(
                    first.c.application_id == Determination.application_id,
                    first.c.decided_at == Determination.created_at,
                ),
            )
            .join(Application, Application.id == Determination.application_id)
        ).all()
        found: dict[str, list[int]] = defaultdict(list)
        for actor, _, filed, decided_at in rows:
            found[actor].append((decided_at.astimezone(RHODE_ISLAND).date() - filed).days)
        return found

    def _waiting(self) -> list[QueueOut]:
        tasks = TaskQueues(self.session).read().out

        def day(value: date | datetime) -> date:
            return value.astimezone(RHODE_ISLAND).date() if isinstance(value, datetime) else value

        def queue(name: Any, days: list[date | datetime]) -> QueueOut:
            return QueueOut(queue=name, count=len(days), oldest=min(map(day, days), default=None))

        return [
            queue("to_decide", [t.application_date for t in tasks.to_decide]),
            queue("notices", [t.decided_at for t in tasks.notices]),
            queue("changes", [t.changed_at for t in tasks.changes]),
            queue("renewals", [t.renewal_due_date for t in tasks.renewals]),
            queue("restorations", [t.decided_at for t in tasks.restorations]),
            queue("reminders", [t.due for t in tasks.reminders]),
            queue("hearings", [t.requested_on for t in tasks.hearings]),
            queue(
                "unfinished",
                [t.application_date or t.saved_at for t in tasks.unfinished],
            ),
        ]
