"""An application saved to finish later (#42): docs/architecture/application-drafts.md.

A draft is not evidence and records no fact: it is what a worker typed into the intake form, kept
encrypted until it is filed or discarded, then erased. Its id is the form's ``submission_key``, so
filing the application closes it, and filing it twice records it once.
"""

import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import Date, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin
from app.db.types import str_enum


class DraftForm(StrEnum):
    """Which intake form it was typed into."""

    SNAP = "snap"
    ONE = "one"  # the application for several programs


class DraftClosed(StrEnum):
    FILED = "filed"
    DISCARDED = "discarded"


class ApplicationDraft(CreatedAtMixin, Base):
    __tablename__ = "application_draft"
    # Open drafts, the household's days counted from the application date (the migration also
    # checks that a closed draft keeps nothing that was typed).
    __table_args__ = (
        Index(
            "ix_application_draft_open",
            "application_date",
            postgresql_where=text("closed_at IS NULL"),
        ),
    )
    # What was typed may say who is disabled or pregnant.
    audit_data_classes = frozenset({"pii", "phi"})

    # The form's submission_key: the same key files the application (#127).
    submission_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    form: Mapped[DraftForm] = mapped_column(str_enum(DraftForm, 10))
    # The application date typed, if it is a date: the household's days run from it.
    application_date: Mapped[date | None] = mapped_column(Date)
    # Encrypted with the PII key (FieldCipher), each bound to this draft; none once closed.
    content_ciphertext: Mapped[str | None] = mapped_column(Text)
    names_ciphertext: Mapped[str | None] = mapped_column(Text)
    # An HMAC of the content (blind index key), to tell a resent save from someone else's.
    content_digest: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer)
    created_by: Mapped[str] = mapped_column(String(200))  # actor ids, never names
    # The organization of whoever started it, if any: its colleagues see it too (migration 0034).
    # Set once, by the database, from the starter's membership; the API may not change it.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organization.id")
    )
    saved_by: Mapped[str] = mapped_column(String(200))
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_as: Mapped[DraftClosed | None] = mapped_column(str_enum(DraftClosed, 10))
    # Who filed it or threw it away: an actor id, never a name. Kept for the audit trail after
    # what was typed is erased; the last to save it may be someone else.
    closed_by: Mapped[str | None] = mapped_column(String(200))

    @property
    def id(self) -> uuid.UUID:
        """The audit log names rows by ``id``."""
        return self.submission_key
