"""Operations on bitemporal evidence (see :mod:`app.db.temporal`).

Vocabulary, borrowed from case-management practice:

* **record**: a new fact starts a new lineage.
* **correct**: we were wrong about a fact. A new version replaces it for the same fact.
  Old determinations can still be replayed "as known at" the time.
* **change**: the world changed on an effective date. The current fact ends and a successor
  in the same lineage begins (e.g. a raise from 2026-07-01).
* **end**: the fact stops being true on a date (e.g. the job ended).
* **retract**: the fact was entered in error and never applied. It stops being believed, with
  no replacement.

All writes are append-only. Nothing here commits: callers own the transaction, and every
statement in one transaction shares the same transaction time (``now()``).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.core.logging import get_logger
from app.db.temporal import EvidenceBase, EvidenceSource, VerificationStatus, valid_range
from app.services.audit import audit_rows

log = get_logger(__name__)


class _Keep:
    """Sentinel: keep the existing value (distinct from ``None``, which means open-ended)."""

    def __repr__(self) -> str:
        return "KEEP"


KEEP = _Keep()


class EvidenceError(Exception):
    """Base class for evidence operation errors."""


class FactNotFoundError(EvidenceError):
    pass


class SameTransactionError(EvidenceError):
    """The version was recorded in the current transaction, so it cannot be superseded.

    Recorded time comes from ``now()`` (transaction start); a version recorded and superseded
    in one transaction would have an empty recorded period. Commit first, or record the
    corrected values directly.
    """


class TemporalConflictError(EvidenceError):
    """The requested valid period would overlap another fact in the same lineage.

    Raised from a failed flush: the caller must roll back the transaction.
    """


@dataclass(frozen=True)
class Provenance:
    """Who/where a fact came from. Applied to every new version written by an operation."""

    source: EvidenceSource
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    reported_by_person_id: uuid.UUID | None = None
    reported_on: date | None = None
    change_reason: str | None = None


def _is_current(model: type[EvidenceBase]) -> Any:
    return func.upper_inf(model.recorded_period)


class EvidenceRepository[T: EvidenceBase]:
    """Append-only operations for one evidence model."""

    def __init__(self, session: Session, model: type[T]) -> None:
        self.session = session
        self.model = model

    # -- reads --------------------------------------------------------------------------

    def as_of(
        self,
        valid_at: date,
        known_at: datetime | None = None,
        *,
        where: Sequence[ColumnElement[bool]] = (),
        **filters: Any,
    ) -> list[T]:
        """Facts true on ``valid_at`` as believed at ``known_at`` (default: now).

        ``filters`` are equality matches on columns; ``where`` adds arbitrary conditions.
        """
        m = self.model
        known = known_at if known_at is not None else func.now()
        stmt = (
            select(m)
            .where(m.valid_period.contains(valid_at))
            .where(m.recorded_period.contains(known))
            .where(*where)
            .filter_by(**filters)
            .order_by(func.lower(m.valid_period))
        )
        return list(self.session.scalars(stmt))

    def during(
        self,
        start: date,
        end: date,
        known_at: datetime | None = None,
        *,
        where: Sequence[ColumnElement[bool]] = (),
        **filters: Any,
    ) -> list[T]:
        """Facts true on any day from ``start`` up to, not including, ``end``, as believed at
        ``known_at`` (default: now): a stay that began and ended within a month, say."""
        m = self.model
        known = known_at if known_at is not None else func.now()
        stmt = (
            select(m)
            .where(m.valid_period.overlaps(Range(start, end, bounds="[)")))
            .where(m.recorded_period.contains(known))
            .where(*where)
            .filter_by(**filters)
            .order_by(func.lower(m.valid_period))
        )
        return list(self.session.scalars(stmt))

    def timeline(self, lineage_id: uuid.UUID, known_at: datetime | None = None) -> list[T]:
        """All facts in a lineage across valid time, as believed at ``known_at``."""
        m = self.model
        known = known_at if known_at is not None else func.now()
        stmt = (
            select(m)
            .where(m.lineage_id == lineage_id)
            .where(m.recorded_period.contains(known))
            .order_by(func.lower(m.valid_period))
        )
        return list(self.session.scalars(stmt))

    def history(self, fact_id: uuid.UUID) -> list[T]:
        """Every recorded version of one fact, oldest belief first."""
        m = self.model
        stmt = select(m).where(m.fact_id == fact_id).order_by(func.lower(m.recorded_period), m.id)
        return list(self.session.scalars(stmt))

    def current(self, fact_id: uuid.UUID) -> T:
        m = self.model
        stmt = select(m).where(m.fact_id == fact_id).where(_is_current(m)).with_for_update()
        row = self.session.scalars(stmt).one_or_none()
        if row is None:
            raise FactNotFoundError(f"no current version of fact {fact_id}")
        return row

    # -- writes -------------------------------------------------------------------------

    def record(
        self,
        provenance: Provenance,
        valid_from: date,
        valid_to: date | None = None,
        *,
        lineage_id: uuid.UUID | None = None,
        **payload: Any,
    ) -> T:
        """Record a new fact. With ``lineage_id``, adds a period to an existing lineage."""
        row = self._new_version(
            fact_id=uuid.uuid4(),
            lineage_id=lineage_id or uuid.uuid4(),
            valid_period=valid_range(valid_from, valid_to),
            provenance=provenance,
            payload=payload,
        )
        self._flush(row)
        audit_rows(self.session, AuditAction.CREATE, [row])
        log.debug("evidence_recorded", table=self._table, fact_id=str(row.fact_id))
        return row

    def correct(
        self,
        fact_id: uuid.UUID,
        provenance: Provenance,
        *,
        valid_from: date | None = None,
        valid_to: date | _Keep | None = KEEP,
        **changes: Any,
    ) -> T:
        """Replace the current version of a fact. Unspecified fields carry forward.

        ``valid_to=None`` makes the fact open-ended; omit it to keep the existing end.
        """
        old = self.current(fact_id)
        start = valid_from if valid_from is not None else old.valid_period.lower
        end = old.valid_period.upper if isinstance(valid_to, _Keep) else valid_to
        if start is None:  # pragma: no cover - prevented by valid_period_has_start
            raise EvidenceError(f"fact {fact_id} has no valid-period start")
        self._supersede(old)
        row = self._new_version(
            fact_id=old.fact_id,
            lineage_id=old.lineage_id,
            valid_period=valid_range(start, end),
            provenance=provenance,
            payload={**self._payload(old), **changes},
        )
        self._flush(row)
        audit_rows(self.session, AuditAction.UPDATE, [row])
        log.debug("evidence_corrected", table=self._table, fact_id=str(fact_id))
        return row

    def change(
        self, lineage_id: uuid.UUID, effective: date, provenance: Provenance, **changes: Any
    ) -> T:
        """From ``effective``, the lineage's fact changes. Returns the successor fact.

        The fact containing ``effective`` is cut at that date, and a successor covering the
        rest of its period carries the changes. If ``effective`` is the fact's first day, the
        fact is corrected in place instead, since there is nothing to keep before it.
        """
        old = self._containing(lineage_id, effective)
        start = old.valid_period.lower
        end = old.valid_period.upper
        if start == effective:
            return self.correct(old.fact_id, provenance, **changes)
        self._supersede(old)
        truncated = self._new_version(
            fact_id=old.fact_id,
            lineage_id=lineage_id,
            valid_period=valid_range(start, effective),  # type: ignore[arg-type]
            provenance=self._carry(old),
            payload=self._payload(old),
        )
        self.session.add(truncated)
        successor = self._new_version(
            fact_id=uuid.uuid4(),
            lineage_id=lineage_id,
            valid_period=valid_range(effective, end),
            provenance=provenance,
            payload={**self._payload(old), **changes},
        )
        self._flush(successor)
        audit_rows(self.session, AuditAction.UPDATE, [truncated, successor])
        log.debug("evidence_changed", table=self._table, lineage_id=str(lineage_id))
        return successor

    def end(self, lineage_id: uuid.UUID, effective: date, provenance: Provenance) -> T | None:
        """The lineage's fact stops being true from ``effective`` (exclusive end date).

        Returns the shortened fact, or None if ``effective`` was its first day (retracted).
        """
        old = self._containing(lineage_id, effective)
        if old.valid_period.lower == effective:
            self.retract(old.fact_id)
            return None
        return self.correct(old.fact_id, provenance, valid_to=effective)

    def retract(self, fact_id: uuid.UUID, provenance: Provenance | None = None) -> None:
        """Stop believing a fact entirely (entered in error). History keeps the old version.

        ``provenance``: what shows that it was never so. It is kept on a closing version whose
        recorded period is empty: it was never believed, so no read "as known at" any time
        returns it, and :meth:`history` has it last.
        """
        old = self.current(fact_id)
        self._supersede(old)
        rows = [old]
        if provenance is not None:
            closing = self._new_version(
                fact_id=old.fact_id,
                lineage_id=old.lineage_id,
                valid_period=old.valid_period,
                provenance=provenance,
                payload=self._payload(old),
            )
            closing.recorded_period = Range(empty=True)
            self._flush(closing)
            rows.append(closing)
        audit_rows(self.session, AuditAction.DELETE, rows)
        log.debug("evidence_retracted", table=self._table, fact_id=str(fact_id))

    # -- internals ----------------------------------------------------------------------

    @property
    def _table(self) -> str:
        return str(self.model.__tablename__)

    def _containing(self, lineage_id: uuid.UUID, on: date) -> T:
        m = self.model
        stmt = (
            select(m)
            .where(m.lineage_id == lineage_id)
            .where(m.valid_period.contains(on))
            .where(_is_current(m))
            .with_for_update()
        )
        row = self.session.scalars(stmt).one_or_none()
        if row is None:
            raise FactNotFoundError(f"lineage {lineage_id} has no fact valid on {on}")
        return row

    def _supersede(self, row: T) -> None:
        m = self.model
        recorded_now = self.session.scalar(
            select(func.lower(m.recorded_period) >= func.now()).where(m.id == row.id)
        )
        if recorded_now:
            raise SameTransactionError(
                f"{self._table} version {row.id} was recorded in this transaction"
            )
        self.session.execute(
            update(m)
            .where(m.id == row.id)
            .values(recorded_period=func.tstzrange(func.lower(m.recorded_period), func.now()))
        )
        self.session.expire(row)

    def _payload(self, row: T) -> dict[str, Any]:
        return {k: getattr(row, k) for k in self.model.payload_columns()}

    @staticmethod
    def _carry(row: EvidenceBase) -> Provenance:
        return Provenance(
            source=row.source,
            verification_status=row.verification_status,
            reported_by_person_id=row.reported_by_person_id,
            reported_on=row.reported_on,
            change_reason=row.change_reason,
        )

    def _new_version(
        self,
        *,
        fact_id: uuid.UUID,
        lineage_id: uuid.UUID,
        valid_period: Range[Any],
        provenance: Provenance,
        payload: dict[str, Any],
    ) -> T:
        return self.model(
            fact_id=fact_id,
            lineage_id=lineage_id,
            valid_period=valid_period,
            source=provenance.source,
            verification_status=provenance.verification_status,
            reported_by_person_id=provenance.reported_by_person_id,
            reported_on=provenance.reported_on,
            change_reason=provenance.change_reason,
            **payload,
        )

    def _flush(self, row: T) -> None:
        self.session.add(row)
        try:
            self.session.flush()
        except IntegrityError as exc:
            if "lineage_no_overlap" in str(exc.orig):
                raise TemporalConflictError(
                    "valid period overlaps another fact in the same lineage"
                ) from exc
            raise
