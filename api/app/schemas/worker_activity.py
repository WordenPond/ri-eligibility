"""The supervisor's dashboard: what each worker did, and what is waiting (ADR 0011, #337).
docs/architecture/worker-activity.md."""

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class WorkerOut(_Out):
    """One member of staff and their counts for the period. No person and no value: counts only.
    ``days_to_decide_*``: from filing to the first decision on an application, for the first
    decisions they made; null when they made none."""

    staff_id: uuid.UUID
    username: str | None
    roles: list[str]
    last_seen_at: datetime
    applications_filed: int
    decisions_made: int
    notices_given: int
    records_changed: int
    people_opened: int
    first_decisions: int
    days_to_decide_average: float | None
    days_to_decide_longest: int | None


QueueName = Literal[
    "to_decide",
    "notices",
    "changes",
    "renewals",
    "restorations",
    "reminders",
    "hearings",
    "unfinished",
]


class QueueOut(_Out):
    """A queue of the task page (task-queues.md), statewide: nothing is assigned to a worker.
    ``oldest``: the day its first item sorts by (filed, decided, changed, due, decided owing a
    month, hearing asked for, or saved)."""

    queue: QueueName
    count: int
    oldest: date | None


class WorkerActivityOut(_Out):
    since: date
    until: date  # both days in Rhode Island, inclusive
    workers: list[WorkerOut]
    waiting: list[QueueOut]


class EventOut(_Out):
    """One thing a worker did, as the audit log has it: what, why, on which rows and about whom,
    by id. Never a name or a value; a person's case view shows the rest, and records its own
    disclosure."""

    event_id: uuid.UUID
    seq: int
    occurred_at: datetime
    action: str
    purpose: str
    reason: str | None  # break-the-glass: the reason they gave
    outcome: str  # success, denied or error
    resource_type: str
    resource_ids: list[uuid.UUID]
    subject_person_ids: list[uuid.UUID]
    data_classes: list[str]


class WorkerEventsOut(_Out):
    """A page of one worker's actions, newest first (ADR 0011, #338). ``next_before``: pass it as
    ``before`` for the next page; null on the last one."""

    staff_id: uuid.UUID
    username: str | None
    since: date
    until: date
    events: list[EventOut]
    next_before: int | None
