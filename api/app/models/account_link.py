"""A sign-in linked to the person it is, or acts for (#20): docs/architecture/account-links.md.

Not evidence: an access record. A worker issues it with a one-time code (only a keyed digest of
the code is kept); the signed-in person claims it with the code; a worker ends it. Row-level
security then lets that sign-in see the person's records (``RecordScope.OWN``).
"""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin
from app.db.types import str_enum


class LinkKind(StrEnum):
    SELF = "self"  # the sign-in is the person
    REPRESENTATIVE = "representative"  # it acts for them, under a designation (#42)


class AccountLink(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "account_link"
    __table_args__ = (
        UniqueConstraint("code_digest", name="uq_account_link_code_digest"),
        CheckConstraint("kind IN ('self', 'representative')", name="kind"),
        CheckConstraint(
            "(kind = 'representative') = (representative_lineage_id IS NOT NULL)",
            name="representative",
        ),
        CheckConstraint("(subject IS NULL) = (linked_at IS NULL)", name="linked"),
        CheckConstraint("(ended_at IS NULL) = (ended_by IS NULL)", name="ended"),
    )

    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id"), index=True
    )
    kind: Mapped[LinkKind] = mapped_column(str_enum(LinkKind, 20))
    # The designation (a person_fact lineage) a representative acts under.
    representative_lineage_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    code_digest: Mapped[str] = mapped_column(String(64))  # keyed digest; the code is never kept
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    issued_by: Mapped[str] = mapped_column(String(200))  # actor id, never a name
    subject: Mapped[str | None] = mapped_column(String(200), index=True)  # the sign-in, once linked
    linked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_by: Mapped[str | None] = mapped_column(String(200))
