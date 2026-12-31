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

A determination whose inputs include federal tax information (FTI) keeps its input snapshot and
trace, with their hashes, in ``fti.fti_determination`` (#88, IRS Pub 1075): the public row has
only the rest. Reading them needs FTI access, which row-level security enforces too.
"""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ColumnElement,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
    select,
    text,
    union,
)
from sqlalchemy.dialects.postgresql import ARRAY, DATERANGE, JSONB, TSTZRANGE, UUID, Range
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.db.temporal import FTI_SCHEMA
from app.db.types import str_enum
from app.rules import Outcome, Program


def _held_property(name: str, public: str) -> Any:
    """One of the four values a determination holds in its own row, or, when it used federal tax
    information, in its FTI part. Setting it fills the FTI part when ``fti`` is set (#88)."""

    def get(row: "Determination") -> Any:
        held = row._held()
        return getattr(held, public if held is row else name)

    def put(row: "Determination", value: Any) -> None:
        if row.fti:
            if row.fti_part is None:
                row.fti_part = FtiDetermination()
            setattr(row.fti_part, name, value)
        else:
            setattr(row, public, value)

    return property(get, put)


def about(person_id: uuid.UUID) -> ColumnElement[bool]:
    """Whether a determination is about this person, or has facts about them in it. Who else a
    decision names is looked up by the database's own function, since row-level security keeps
    the API from using the index on an array (migration 0042)."""
    naming = func.rie_determinations_naming(person_id)
    applied = select(Determination.id).where(Determination.person_id == person_id)
    return Determination.id.in_(union(applied, select(naming)))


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
    # Its inputs include federal tax information, so what follows is in ``fti_part`` (#88).
    fti: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    # Use ``input_snapshot``, ``input_hash``, ``trace`` and ``trace_hash``: these four are empty
    # when ``fti`` is set.
    public_input: Mapped[dict[str, Any] | None] = mapped_column("input_snapshot", JSONB)
    public_input_hash: Mapped[str | None] = mapped_column("input_hash", String(64))
    outcome: Mapped[Outcome] = mapped_column(str_enum(Outcome, 30))
    reason_codes: Mapped[list[str]] = mapped_column(ARRAY(String(40)))
    public_trace: Mapped[dict[str, Any] | None] = mapped_column("trace", JSONB)
    public_trace_hash: Mapped[str | None] = mapped_column("trace_hash", String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str] = mapped_column(String(200))  # actor id, never a name
    # Row-level security hides it from a context without FTI access: it then loads as None.
    fti_part: Mapped["FtiDetermination | None"] = relationship(lazy="select")

    __table_args__ = (
        CheckConstraint(
            "CASE WHEN fti THEN num_nonnulls(input_snapshot, input_hash, trace, trace_hash) = 0 "
            "ELSE num_nulls(input_snapshot, input_hash, trace, trace_hash) = 0 END",
            name="fti_apart",
        ),
        # Used only through ``about``: see there.
        Index("ix_determination_other_person_ids", "other_person_ids", postgresql_using="gin"),
    )

    def _held(self) -> "Determination | FtiDetermination":
        """Where the snapshot and trace are: this row, or its FTI part if it may be read."""
        if not self.fti:
            return self
        if self.fti_part is None:
            raise FtiNotVisibleError(
                "this determination used federal tax information, and the request may not read it"
            )
        return self.fti_part

    input_snapshot = _held_property("input_snapshot", "public_input")
    input_hash = _held_property("input_hash", "public_input_hash")
    trace = _held_property("trace", "public_trace")
    trace_hash = _held_property("trace_hash", "public_trace_hash")

    @property
    def demo(self) -> bool:
        """Made in DEMO MODE, with a figure that nobody had reviewed. Never a real decision."""
        return bool(self.draft_parameters)


class FtiNotVisibleError(PermissionError):
    """The determination used federal tax information, and the current context may not read it."""


class FtiDetermination(Base):
    """The input snapshot and trace of a determination that used federal tax information, kept
    apart in the ``fti`` schema (#88, IRS Pub 1075). Insert-only like the determination, and
    visible only to a context with FTI access. Audited with its determination, whose events then
    carry the ``fti`` data class."""

    __tablename__ = "fti_determination"
    __table_args__ = ({"schema": FTI_SCHEMA},)

    determination_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("determination.id"), primary_key=True
    )
    input_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    input_hash: Mapped[str] = mapped_column(String(64))
    trace: Mapped[dict[str, Any]] = mapped_column(JSONB)
    trace_hash: Mapped[str] = mapped_column(String(64))


class DeterminationReport(Base):
    """What reports read of a determination, written with it (#399, reports.md).

    The input snapshot and the trace are kept apart from their row, one more read from disk for
    each, and a trace is tens of kilobytes: with hundreds of thousands of decisions that is most of
    a report's time (load-test.md). So the few values reports take out of them are copied here.
    Insert-only, like the determination, and visible as it is (``person_id``, under the same
    policy). For a decision that used federal tax information it holds nothing from them: their
    snapshot and trace are in the ``fti`` schema, which a report may not read.

    ``recertifies``: the last day of the SNAP certification period it recertifies. ``late``: what a
    SNAP household gave late by its own fault, each ``{"fact", "given_on"}``, from day 30 and after
    the period. ``concluded``: what the rule concluded, only the values named in
    ``REPORTED`` (``app/services/determinations.py``)."""

    __tablename__ = "determination_report"

    determination_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("determination.id"), primary_key=True
    )
    person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("person.id"))
    recertifies: Mapped[date | None] = mapped_column()
    late: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    concluded: Mapped[dict[str, Any]] = mapped_column(JSONB)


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
