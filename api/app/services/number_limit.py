"""How many identifiers one user may compare with every record (AC-7, SI-10).

A Social Security number given as an answer (docs/architecture/snap-answers.md#how-many-numbers)
or a Medicare Beneficiary Identifier a worker records (docs/architecture/tmsis.md) is compared
with every record, and a refusal shows that it is on someone's. Without a limit, either route
could be used to find out which numbers are on record. So each number given is counted, and
audited as a search, *before* it is compared: refusing only some would itself say which are.

Counted from the audit log, so the limit holds across processes; one count at a time per user
and kind of number. The audit log writes in its own transaction, so a count stands whatever
happens to the caller's.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, Outcome, current_context
from app.models.audit import AuditEvent
from app.models.person import IdentifierType
from app.services.audit import default_audit_log


def answered(kind: IdentifierType) -> list[str]:
    """The fields of the audit event of a number of ``kind`` given: an identifier search, marked
    so that these can be counted."""
    return [f"value:{kind.value}", "answer"]


@dataclass(frozen=True)
class Limit:
    numbers: int
    window: timedelta


class BusyError(Exception):
    """The same user is giving a number of this kind at this very moment: try again in a new
    transaction."""


class TooManyNumbersError(Exception):
    """Refused: ``retry_after`` seconds until one may be given again."""

    def __init__(self, retry_after: int) -> None:
        super().__init__("Too many numbers given lately")
        self.retry_after = retry_after


def count_a_number(session: Session, kind: IdentifierType, person: uuid.UUID, limit: Limit) -> None:
    """Count a number of ``kind`` given about ``person`` against the user's limit, or refuse
    it. Raises ``BusyError`` or ``TooManyNumbersError``; the refusal is audited too."""
    actor, fields = current_context().actor_id, answered(kind)
    lock = func.hashtextextended(f"{kind.value}-answer:{actor}", 0)
    if not session.scalar(select(func.pg_try_advisory_xact_lock(lock))):
        raise BusyError
    now = datetime.now(UTC)
    given = session.scalars(
        select(AuditEvent.occurred_at)
        .where(AuditEvent.actor_id == actor)
        .where(AuditEvent.occurred_at > now - limit.window)
        .where(AuditEvent.action == AuditAction.SEARCH)
        .where(AuditEvent.resource_type == "person_identifier")
        .where(AuditEvent.outcome == Outcome.SUCCESS)
        .where(AuditEvent.fields.contains(fields))
        .order_by(AuditEvent.occurred_at.desc())
        .limit(limit.numbers)
    ).all()
    refused = len(given) >= limit.numbers
    default_audit_log().record(
        AuditAction.SEARCH,
        "person_identifier",
        [],
        subject_person_ids=[person],
        data_classes=["pii"],
        fields=fields,
        outcome=Outcome.DENIED if refused else Outcome.SUCCESS,
    )
    if refused:
        # Until the oldest of those counted leaves the window.
        free = given[-1] + limit.window - now
        raise TooManyNumbersError(max(1, int(free.total_seconds()) + 1))
