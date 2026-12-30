"""Who touched a person's record, and why, a page at a time (docs/architecture/audit-log.md)."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import ActorType, AuditAction
from app.models.staff import StaffMember
from app.schemas.access_history import AccessEventOut, AccessHistoryOut
from app.services.audit import default_audit_log
from app.services.person import PersonNotFoundError, PersonService

# The events of one page: a design choice, not a policy figure.
PAGE = 200


class AccessHistory:
    def __init__(self, session: Session) -> None:
        self.session = session

    def read(self, person_id: uuid.UUID, before: int | None = None) -> AccessHistoryOut:
        """The events about this person on every record of theirs, merges included, newest first.
        Someone not on record has none. The read is itself recorded about the person."""
        records = self._records(person_id)
        log = default_audit_log()
        found = log.access_history(*records, before=before, limit=PAGE + 1)
        shown = found[:PAGE]
        names = self._usernames({e.actor_id for e in shown if e.actor_type is ActorType.USER})
        out = AccessHistoryOut(
            person_id=person_id,
            merged_person_ids=records[1:],
            events=[
                AccessEventOut(
                    event_id=e.event_id,
                    seq=e.seq,
                    occurred_at=e.occurred_at,
                    actor_id=e.actor_id,
                    actor_type=e.actor_type,
                    username=names.get(e.actor_id) if e.actor_type is ActorType.USER else None,
                    action=e.action,
                    purpose=e.purpose,
                    reason=e.reason,
                    resource_type=e.resource_type,
                    resource_ids=e.resource_ids,
                    data_classes=e.data_classes,
                    fields=e.fields,
                    outcome=e.outcome,
                )
                for e in shown
            ],
            next_before=shown[-1].seq if len(found) > PAGE else None,
        )
        log.record(
            AuditAction.READ,
            "audit_event",
            [e.event_id for e in shown],
            subject_person_ids=records,
            fields=sorted(AccessEventOut.model_fields),
        )
        return out

    def _records(self, person_id: uuid.UUID) -> list[uuid.UUID]:
        """The id asked for, then every other record of the same person."""
        people = PersonService(self.session)
        try:
            everyone = people.records_of(people.resolve(person_id).id)
        except PersonNotFoundError:
            everyone = set()
        return [person_id, *sorted(everyone - {person_id})]

    def _usernames(self, actor_ids: set[str]) -> dict[str, str | None]:
        rows = self.session.execute(
            select(StaffMember.actor_id, StaffMember.username).where(
                StaffMember.actor_id.in_(actor_ids)
            )
        )
        return {actor: username for actor, username in rows}
