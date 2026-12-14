"""Immutable determinations and the eligibility segments they grant (#23).

A determination records everything needed to reproduce it: the rule and version, the dates
evaluated, the recorded time of the evidence read, the parameter snapshot, the rule set and
release, the input snapshot, the outcome with reason codes, and the full explanation trace. It
also lists the figures it used that nobody had reviewed, which only DEMO MODE allows (#136).
Rows are insert-only (``rie_immutable_guard``), so whom and which application it is about are
recorded with it.

An eligibility segment is a period a person is eligible for a program, granted by one
determination. Segments are bitemporal: a later determination covering part of a period closes
the old segment in recorded time and records what remains of it beside the new one, so the
current segments of a person and program never overlap (an exclusion constraint).
"""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, func, text
from sqlalchemy.dialects.postgresql import ARRAY, DATERANGE, JSONB, TSTZRANGE, UUID, Range
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.db.types import str_enum
from app.rules import Outcome, Program


class Determination(UUIDPrimaryKeyMixin, Base):
    """``person_id`` is who applied. ``other_person_ids`` is everyone else whose facts are in the
    snapshot and the trace, so that the audit log can name all of them."""

    __tablename__ = "determination"
    # The facts can include a disability, a pregnancy or whether someone is fit for work.
    audit_data_classes = frozenset({"pii", "phi"})

    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id"), index=True
    )
    other_person_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), default=list, server_default=text("'{}'")
    )
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("application.id"), index=True
    )
    program: Mapped[Program] = mapped_column(str_enum(Program, 30))
    rule_id: Mapped[str] = mapped_column(String(120))
    rule_version: Mapped[int] = mapped_column(Integer)
    dates: Mapped[dict[str, Any]] = mapped_column(JSONB)
    evidence_as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    params_as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    param_snapshot_hash: Mapped[str] = mapped_column(String(64))
    draft_parameters: Mapped[list[str]] = mapped_column(
        ARRAY(String(120)), default=list, server_default=text("'{}'")
    )
    release_ref: Mapped[str | None] = mapped_column(String(64))
    ruleset_fingerprint: Mapped[str] = mapped_column(String(64))
    input_type: Mapped[str] = mapped_column(String(200))
    input_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    input_hash: Mapped[str] = mapped_column(String(64))
    outcome: Mapped[Outcome] = mapped_column(str_enum(Outcome, 30))
    reason_codes: Mapped[list[str]] = mapped_column(ARRAY(String(40)))
    trace: Mapped[dict[str, Any]] = mapped_column(JSONB)
    trace_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str] = mapped_column(String(200))  # actor id, never a name

    @property
    def demo(self) -> bool:
        """Made in DEMO MODE, with a figure that nobody had reviewed. Never a real decision."""
        return bool(self.draft_parameters)


class EligibilitySegment(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "eligibility_segment"

    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id"), index=True
    )
    program: Mapped[Program] = mapped_column(str_enum(Program, 30))
    eligibility_group: Mapped[str | None] = mapped_column(String(40))
    period: Mapped[Range[date]] = mapped_column(DATERANGE)
    determination_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("determination.id"), index=True
    )
    # The later decision that cut the period short, when one did.
    ended_by_determination_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("determination.id")
    )
    recorded_period: Mapped[Range[datetime]] = mapped_column(
        TSTZRANGE, server_default=text("tstzrange(now(), NULL, '[)')")
    )
