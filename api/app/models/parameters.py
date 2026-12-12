"""Policy parameters loaded from ``api/params`` (#21), bitemporal like evidence.

``valid_period`` is when the law applies; ``recorded_period`` is when this system held the
value. A changed or withdrawn value is never overwritten: its row's ``recorded_period`` is
closed and a new row recorded, so a past determination can be replayed against exactly the
parameters it used. Only the schema owner loads parameters; the API reads them.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import DATERANGE, JSONB, TSTZRANGE, UUID, Range
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.db.types import str_enum
from app.params import Provenance, Unit


class ParameterLoad(UUIDPrimaryKeyMixin, Base):
    """One run of ``python -m app.params load``: what changed and the resulting snapshot."""

    __tablename__ = "parameter_load"

    loaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    source_ref: Mapped[str | None] = mapped_column(String(64))  # git commit, when known
    snapshot_hash: Mapped[str] = mapped_column(String(64))
    added: Mapped[int] = mapped_column(Integer)
    retired: Mapped[int] = mapped_column(Integer)
    unchanged: Mapped[int] = mapped_column(Integer)


class ParameterValueRecord(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "parameter_value"
    __table_args__ = (
        CheckConstraint("citation_url LIKE 'https://%'", name="citation_https"),
        CheckConstraint(
            "(provenance = 'reviewed') = (approved_by IS NOT NULL)", name="approval_matches"
        ),
    )

    parameter_id: Mapped[str] = mapped_column(String(120), index=True)
    description: Mapped[str] = mapped_column(Text)
    unit: Mapped[Unit] = mapped_column(str_enum(Unit, 20))
    valid_period: Mapped[Range[Any]] = mapped_column(DATERANGE)
    recorded_period: Mapped[Range[datetime]] = mapped_column(
        TSTZRANGE, server_default=text("tstzrange(now(), NULL, '[)')")
    )
    value: Mapped[Any] = mapped_column(JSONB)
    citation_source: Mapped[str] = mapped_column(Text)
    citation_url: Mapped[str] = mapped_column(Text)
    provenance: Mapped[Provenance] = mapped_column(str_enum(Provenance, 20))
    approved_by: Mapped[str | None] = mapped_column(Text)
    change_ref: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    load_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("parameter_load.id"), index=True
    )
