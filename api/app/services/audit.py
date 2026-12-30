"""Write and check the audit log (#19). Never records a data value, only what and whose.

Each event is written in its **own short transaction** on a separate connection, from a pool that
requests don't use (``get_audit_engine``):
- reads and reveals stay recorded even if the caller's transaction rolls back (the data has
  already been seen);
- the hash-chain lock (``rie_audit_chain``) is held only for one insert.

Writes are recorded once they reach the database (after a successful flush). A write whose
transaction later rolls back still has its audit event; the event records the attempt.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, func, insert, select, text
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, Outcome, current_context, current_request
from app.db.base import Base
from app.db.session import get_audit_engine
from app.db.temporal import EvidenceSource
from app.models.audit import AuditEvent
from app.models.facts import FactTypeRecord

# The order DataClass defines, least to most restrictive (kept here as strings so the
# audit log has no dependency on the fact registry's import graph).
CLASS_ORDER = ("public", "pii", "phi", "ssa", "fti", "42cfr2")
NOT_A_SUBJECT = frozenset({"reported_by_person_id"})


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


class AuditLog:
    def __init__(self, engine: Engine | None = None) -> None:
        self.engine = engine or get_audit_engine()
        self._months: set[date] = set()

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
        ctx = current_context()
        request = current_request()
        now = datetime.now(UTC)
        self._ensure_partition(now.date())
        with self.engine.begin() as conn:
            seq: int = conn.execute(
                insert(AuditEvent)
                .values(
                    occurred_at=now,
                    event_id=uuid.uuid4(),
                    actor_id=ctx.actor_id,
                    actor_type=ctx.actor_type,
                    on_behalf_of=ctx.on_behalf_of,
                    action=action,
                    purpose=ctx.purpose,
                    reason=ctx.reason,
                    resource_type=resource_type,
                    resource_ids=list(resource_ids),
                    subject_person_ids=list(dict.fromkeys(subject_person_ids)),
                    data_classes=sorted(set(data_classes), key=CLASS_ORDER.index),
                    fields=list(fields),
                    outcome=outcome,
                    request_id=request.request_id,
                    client_ip=request.client_ip,
                )
                .returning(AuditEvent.seq)
            ).scalar_one()
        return seq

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
        seqs = []
        for table, group in by_table.items():
            seqs.append(
                self.record(
                    action,
                    table,
                    [r.id for r in group],  # type: ignore[attr-defined]
                    subject_person_ids=[p for r in group for p in subjects_of(r)],
                    data_classes=[c for r in group for c in classes_of(session, r)],
                    fields=fields,
                )
            )
        return seqs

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
