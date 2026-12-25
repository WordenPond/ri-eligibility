"""Who touched a person's record, and why (#19): docs/architecture/audit-log.md."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.core.audit import ActorType, AuditAction, Outcome, Purpose


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AccessEventOut(_Out):
    """One event of the audit log about the person: who, what and why, never the data itself.
    How many other people it was about is not said."""

    event_id: uuid.UUID
    seq: int
    occurred_at: datetime
    actor_id: str
    actor_type: ActorType
    username: str | None  # a member of staff's (staff_member); null for anyone else
    action: AuditAction
    purpose: Purpose
    reason: str | None  # break-the-glass: the reason they gave
    resource_type: str
    resource_ids: list[uuid.UUID]
    data_classes: list[str]
    fields: list[str]
    outcome: Outcome


class AccessHistoryOut(_Out):
    """A page of a person's access history, newest first. ``merged_person_ids``: the records
    merged into theirs, or theirs into, whose events are included. ``next_before``: pass it as
    ``before`` for the next page; null on the last one."""

    person_id: uuid.UUID
    merged_person_ids: list[uuid.UUID]
    events: list[AccessEventOut]
    next_before: int | None
