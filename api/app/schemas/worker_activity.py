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
    "to_decide", "notices", "changes", "renewals", "restorations", "reminders", "unfinished"
]


class QueueOut(_Out):
    """A queue of the task page (task-queues.md), statewide: nothing is assigned to a worker.
    ``oldest``: the day its first item sorts by (filed, decided, changed, due, decided owing a
    month, or saved)."""

    queue: QueueName
    count: int
    oldest: date | None


class WorkerActivityOut(_Out):
    since: date
    until: date  # both days in Rhode Island, inclusive
    workers: list[WorkerOut]
    waiting: list[QueueOut]
