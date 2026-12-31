"""Write and check the audit log (#19). Never records a data value, only what and whose.

Events are written in **short transactions of their own** on a separate connection, from a pool
that requests don't use (``get_audit_engine``):
- reads and reveals stay recorded even if the caller's transaction rolls back (the data has
  already been seen);
- the hash-chain lock (``rie_audit_chain``) is held only for one insert.

There is one chain, so one transaction at a time can write to it. Events that arrive while one is
being written therefore wait together and go in the next one (``_Batches``). Nobody is answered
before their own events are committed.

Writes are recorded once they reach the database (after a successful flush). A write whose
transaction later rolls back still has its audit event; the event records the attempt.
"""

import threading
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, func, insert, select, text
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError, StatementError
from sqlalchemy.orm import Session

from app.core.audit import (
    ActorType,
    AuditAction,
    AuditContext,
    Outcome,
    Purpose,
    acting_as,
    current_context,
    current_request,
)
from app.db.base import Base
from app.db.session import get_audit_engine
from app.db.temporal import EvidenceSource
from app.models.audit import AuditEvent
from app.models.facts import FactTypeRecord

# The order DataClass defines, least to most restrictive (kept here as strings so the
# audit log has no dependency on the fact registry's import graph).
CLASS_ORDER = ("public", "pii", "phi", "ssa", "fti", "42cfr2")
NOT_A_SUBJECT = frozenset({"reported_by_person_id"})


Event = dict[str, Any]

# Who writes a batch to the database. Each event names its own actor; the batch can hold several
# people's, and row-level security shows an applicant only their own, so none of them can write it.
WRITER = AuditContext("audit-log", ActorType.SYSTEM, Purpose.SYSTEM_MAINTENANCE)


@dataclass(frozen=True)
class ChainProblem:
    seq: int
    problem: str


def subjects_of(row: Base) -> list[uuid.UUID]:
    """The people a row is about: its ``*person_id`` and ``*person_ids`` columns (a person row
    is about itself)."""
    found: list[uuid.UUID] = []
    if row.__tablename__ == "person":
        found.append(row.id)  # type: ignore[attr-defined]
    for column in row.__table__.columns:
        if column.name.endswith("person_ids"):
            found += getattr(row, column.key)
        elif column.name.endswith("person_id") and column.name not in NOT_A_SUBJECT:
            value = getattr(row, column.key)
            if value is not None:
                found.append(value)
    return list(dict.fromkeys(found))


def classes_of(session: Session, row: Base) -> list[str]:
    """Data classes in a row: the table's own, FTI if IRS-sourced or decided with IRS data, and
    typed attributes'."""
    classes = set(getattr(type(row), "audit_data_classes", {"pii"}))
    if (
        getattr(row, "source", None) == EvidenceSource.FDSH_IRS
        or getattr(row, "fti", False) is True
    ):
        classes.add("fti")  # IRS-sourced evidence, or a determination that used it (#88)
    code = getattr(row, "attributes_type", None) or getattr(row, "fact_type_code", None)
    if code is not None:
        version = getattr(row, "attributes_version", None) or row.fact_type_version  # type: ignore[attr-defined]
        # The foreign key to fact_type guarantees the row exists; get_one fails loudly if not.
        classes.update(session.get_one(FactTypeRecord, (code, version)).data_classes)
    return sorted(classes, key=CLASS_ORDER.index)


class _Waiting:
    """One caller's events: written together, or not at all."""

    def __init__(self, events: list[Event]) -> None:
        self.events = events
        self.seqs: list[int] = []
        self.error: BaseException | None = None
        self.done = False
        # Held until this caller is woken: its events are written, or it is its turn to write. Each
        # has its own, because waking everyone through one shared lock makes them queue for it.
        self.asleep = threading.Lock()
        self.asleep.acquire()


class _Batches:
    """Lets callers on different threads share a transaction. The first to arrive writes; those who
    arrive meanwhile wait, and one of them then writes for all of them. The busier it is, the more
    each transaction carries. There is no thread in the background: nothing waits here without a
    caller who waits for it, so nothing that was answered is lost when the process stops."""

    def __init__(self, write: Callable[[list[Event]], list[int]]) -> None:
        self._write = write
        self._lock = threading.Lock()  # guards the two below; never held while writing
        self._waiting: list[_Waiting] = []
        self._writing = False

    def add(self, events: list[Event]) -> list[int]:
        """Returns once ``events`` are committed, or raises what stopped them."""
        mine = _Waiting(events)
        with self._lock:
            self._waiting.append(mine)
            my_turn = not self._writing
            self._writing = True
        if not my_turn:
            mine.asleep.acquire()
        if not mine.done:
            self._write_waiting()
        if mine.error is not None:
            raise mine.error
        return mine.seqs

    def _write_waiting(self) -> None:
        """Write for everyone waiting, hand over to the next caller, and wake those written for."""
        with self._lock:
            batch, self._waiting = self._waiting, []
        try:
            self._write_all(batch)
        except BaseException as error:
            for w in batch:
                if not w.seqs and w.error is None:
                    w.error = error
        with self._lock:
            following = self._waiting[0] if self._waiting else None
            self._writing = following is not None
        if following is not None:
            following.asleep.release()
        for w in batch:
            w.done = True
            w.asleep.release()

    def _write_all(self, batch: list[_Waiting]) -> None:
        try:
            seqs = iter(self._write([e for w in batch for e in w.events]))
        except StatementError as error:
            # An event was refused, so nothing was written. One caller's bad event must not fail
            # the others: each is tried alone. Any other error (a lost connection) fails them all,
            # since what was written isn't known and trying again could record it twice.
            if isinstance(error, DBAPIError) and not isinstance(error, DataError | IntegrityError):
                raise
            if len(batch) == 1:
                batch[0].error = error
                return
            for w in batch:
                self._write_all([w])
            return
        for w in batch:
            w.seqs = [next(seqs) for _ in w.events]


class AuditLog:
    def __init__(self, engine: Engine | None = None) -> None:
        self.engine = engine or get_audit_engine()
        self._months: set[date] = set()
        self._batches = _Batches(self._insert)

    def record(
        self,
        action: AuditAction,
        resource_type: str,
        resource_ids: Iterable[uuid.UUID],
        *,
        subject_person_ids: Iterable[uuid.UUID] = (),
        data_classes: Iterable[str] = (),
        fields: Iterable[str] = (),
        outcome: Outcome = Outcome.SUCCESS,
    ) -> int:
        """Append one event; returns its sequence number. Raises without an audit context."""
        event = self._event(
            action,
            resource_type,
            resource_ids,
            subject_person_ids=subject_person_ids,
            data_classes=data_classes,
            fields=fields,
            outcome=outcome,
        )
        return self._append([event])[0]

    def _event(
        self,
        action: AuditAction,
        resource_type: str,
        resource_ids: Iterable[uuid.UUID],
        *,
        subject_person_ids: Iterable[uuid.UUID],
        data_classes: Iterable[str],
        fields: Iterable[str],
        outcome: Outcome = Outcome.SUCCESS,
    ) -> Event:
        """What to store, from the caller's own context: someone else may be the one to write it."""
        ctx = current_context()
        request = current_request()
        return {
            "occurred_at": datetime.now(UTC),
            "event_id": uuid.uuid4(),
            "actor_id": ctx.actor_id,
            "actor_type": ctx.actor_type,
            "on_behalf_of": ctx.on_behalf_of,
            "action": action,
            "purpose": ctx.purpose,
            "reason": ctx.reason,
            "resource_type": resource_type,
            "resource_ids": list(resource_ids),
            "subject_person_ids": list(dict.fromkeys(subject_person_ids)),
            "data_classes": sorted(set(data_classes), key=CLASS_ORDER.index),
            "fields": list(fields),
            "outcome": outcome,
            "request_id": request.request_id,
            "client_ip": request.client_ip,
        }

    def _append(self, events: list[Event]) -> list[int]:
        if not events:
            return []
        for e in events:
            self._ensure_partition(e["occurred_at"].date())
        return self._batches.add(events)

    def _insert(self, events: list[Event]) -> list[int]:
        """One transaction: all of ``events``, in their order, or none."""
        with acting_as(WRITER), self.engine.begin() as conn:
            rows = conn.execute(
                insert(AuditEvent).returning(AuditEvent.event_id, AuditEvent.seq), events
            )
            seqs: dict[uuid.UUID, int] = {r.event_id: r.seq for r in rows}
        return [seqs[e["event_id"]] for e in events]

    def record_rows(
        self,
        session: Session,
        action: AuditAction,
        rows: Sequence[Base],
        *,
        fields: Iterable[str] = (),
    ) -> list[int]:
        """One event per table for ``rows``: ids, subjects and data classes taken from them."""
        by_table: dict[str, list[Base]] = {}
        for row in rows:
            by_table.setdefault(row.__tablename__, []).append(row)
        return self._append(
            [
                self._event(
                    action,
                    table,
                    [r.id for r in group],  # type: ignore[attr-defined]
                    subject_person_ids=[p for r in group for p in subjects_of(r)],
                    data_classes=[c for r in group for c in classes_of(session, r)],
                    fields=fields,
                )
                for table, group in by_table.items()
            ]
        )

    def record_disclosure(
        self, session: Session, rows: Sequence[Base], fields: Iterable[str] = ()
    ) -> list[int]:
        """Record that ``rows`` left the server in a response (routes call this)."""
        return self.record_rows(session, AuditAction.READ, rows, fields=fields)

    def access_history(
        self,
        *person_ids: uuid.UUID,
        before: int | None = None,
        limit: int | None = None,
    ) -> list[AuditEvent]:
        """Events about one person, newest first (accounting of disclosures). Several ids are the
        same person's records, merged: an event about more than one of them is given once.
        ``before`` and ``limit`` give a page: the newest ``limit`` events older than that ``seq``.

        Reads through ``rie_access_history`` so the query can use the GIN index on
        ``subject_person_ids``: under row-level security the API's role cannot use it directly,
        because the array operator isn't leakproof (#178)."""
        with Session(self.engine) as s:
            return list(
                s.scalars(
                    select(AuditEvent).from_statement(
                        text(
                            "SELECT DISTINCT ON (e.seq) e.* "
                            "FROM unnest(CAST(:subjects AS uuid[])) AS person (id) "
                            "CROSS JOIN LATERAL rie_access_history(person.id) AS e "
                            "WHERE CAST(:before AS bigint) IS NULL OR e.seq < :before "
                            "ORDER BY e.seq DESC LIMIT :limit"
                        )
                    ),
                    {"subjects": list(person_ids), "before": before, "limit": limit},
                )
            )

    def writers(self, row_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
        """Who wrote each of these rows (actor ids, never names). A row that only closes a record
        is written when that is retracted. Rows without an event are left out."""
        with Session(self.engine) as s:
            found = func.rie_audit_writers(list(row_ids)).table_valued("row_id", "actor_id")
            return {row: actor for row, actor in s.execute(select(found))}

    def verify(self) -> list[ChainProblem]:
        """Recheck the hash chain. Empty means intact."""
        with self.engine.connect() as conn:
            rows = conn.execute(text("SELECT seq, problem FROM rie_audit_verify()")).all()
        return [ChainProblem(r.seq, r.problem) for r in rows]

    def _ensure_partition(self, day: date) -> None:
        month = day.replace(day=1)
        if month in self._months:
            return
        with self.engine.begin() as conn:
            conn.execute(select(func.rie_audit_ensure_partition(month)))
        self._months.add(month)


@lru_cache
def default_audit_log() -> AuditLog:
    return AuditLog()


def audit_rows(session: Session, action: AuditAction, rows: Sequence[Any], **kw: Any) -> None:
    """Shorthand for services: record ``rows`` with the default audit log."""
    default_audit_log().record_rows(session, action, rows, **kw)
