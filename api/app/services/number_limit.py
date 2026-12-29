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


def answered(kind: IdentifierType, how: str = "answer") -> list[str]:
    """The fields of the audit event of a number of ``kind`` given: an identifier search, marked
    with ``how`` it was given (``answer``: by a worker; ``online_filing``: by an applicant), so
    that these can be counted."""
    return [f"value:{kind.value}", how]


@dataclass(frozen=True)
class Limit:
    numbers: int
    window: timedelta


class BusyError(Exception):
    """The same user is giving a number of this kind at this very moment: try again in a new
    transaction."""


class TooManyNumbersError(Exception):
    """Refused: ``retry_after`` seconds until as many may be given again, or ``None`` when that
    many never may be at once."""

    def __init__(self, retry_after: int | None) -> None:
        super().__init__("Too many numbers given lately")
        self.retry_after = retry_after


def count_a_number(session: Session, kind: IdentifierType, person: uuid.UUID, limit: Limit) -> None:
    """Count a number of ``kind`` given about ``person`` against the user's limit, or refuse
    it. Raises ``BusyError`` or ``TooManyNumbersError``; the refusal is audited too."""
    count_numbers(session, kind, limit, subjects=[person])


def count_numbers(
    session: Session,
    kind: IdentifierType,
    limit: Limit,
    *,
    how_many: int = 1,
    subjects: list[uuid.UUID] | None = None,
    how: str = "answer",
    wait: bool = False,
) -> None:
    """Count ``how_many`` numbers of ``kind`` given at once against the user's limit, all of
    them or none: one search event each, or one refusal. ``wait``: wait for the user's other
    count instead of raising ``BusyError``. Raises ``TooManyNumbersError``."""
    actor, fields = current_context().actor_id, answered(kind, how)
    key = f"{kind.value}-{how}:{actor}"
    lock = func.hashtextextended(key, 0)
    if wait:
        session.execute(select(func.pg_advisory_xact_lock(lock)))
    elif not session.scalar(select(func.pg_try_advisory_xact_lock(lock))):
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
    refused = len(given) + how_many > limit.numbers
    audit = default_audit_log()
    for _ in range(1 if refused else how_many):
        audit.record(
            AuditAction.SEARCH,
            "person_identifier",
            [],
            subject_person_ids=subjects or [],
            data_classes=["pii"],
            fields=fields,
            outcome=Outcome.DENIED if refused else Outcome.SUCCESS,
        )
    if refused:
        if how_many > limit.numbers:
            raise TooManyNumbersError(None)
        # Until enough of those counted leave the window: the newest that must is the one
        # that would leave room for ``how_many``.
        free = given[limit.numbers - how_many] + limit.window - now
        raise TooManyNumbersError(max(1, int(free.total_seconds()) + 1))
