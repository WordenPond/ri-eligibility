"""A record of a federal report run to be submitted (ADR 0012, #334): docs/architecture/reports.md.

What is on record changes, and so does the code that counts it, so a report that was submitted is
kept as it was. ``report_run`` is what was reported, like a notice given: insert-only, and no
source for any other figure. It holds totals, never a person's id.
"""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin


class ReportRun(UUIDPrimaryKeyMixin, Base):
    """One report as it was run. ``content`` is all of it (``FormOut``): every total, and every
    blank with its reason. ``params_as_of``: when the policy figures were read. ``updates_id``: the
    earlier run of the same period that this one is submitted in place of. ``demo``: run in DEMO
    MODE, for good, so never to be submitted."""

    __tablename__ = "report_run"
    __table_args__ = (Index("ix_report_run_created_at", "created_at"),)

    report: Mapped[str] = mapped_column(String(40))
    version: Mapped[int] = mapped_column(Integer)
    since: Mapped[date] = mapped_column()
    until: Mapped[date] = mapped_column()
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    params_as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    release_ref: Mapped[str | None] = mapped_column(String(64))
    demo: Mapped[bool] = mapped_column(Boolean)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    updates_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("report_run.id")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str] = mapped_column(String(200))  # actor id, never a name


class ReportRequest(UUIDPrimaryKeyMixin, Base):
    """A report someone asked to be counted (#399). The ``reports`` worker counts it, outside the
    processes that serve pages, and keeps the result as a ``ReportCount``. One with no count yet is
    being prepared. ``keep``: to be kept as a ``ReportRun`` once counted, to submit it;
    ``updates_id``: the earlier run that one is submitted in place of. Insert-only."""

    __tablename__ = "report_request"
    __table_args__ = (Index("ix_report_request_period", "report", "since", "until", "created_at"),)

    report: Mapped[str] = mapped_column(String(40))
    since: Mapped[date] = mapped_column()
    until: Mapped[date] = mapped_column()
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    keep: Mapped[bool] = mapped_column(Boolean)
    updates_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("report_run.id")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str] = mapped_column(String(200))  # actor id, never a name


class ReportCount(Base):
    """What the worker counted for a request: the report (``content``, its ``ReportOut``), or why it
    couldn't (``refused``). ``run_id``: the run it was kept as, when asked to. ``started_at``: when
    counting began; ``created_at``: when it ended. Insert-only, one for each request."""

    __tablename__ = "report_count"

    request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("report_request.id"), primary_key=True
    )
    content: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    refused: Mapped[str | None] = mapped_column(String(60))
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("report_run.id")
    )
    release_ref: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


__all__ = ["ReportCount", "ReportRequest", "ReportRun"]
