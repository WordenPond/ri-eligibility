"""Organizations and who belongs to them (#20, #42): docs/architecture/organizations.md.

A navigator or counselor agency is an ``Organization``; the people it employs who use this system
are its members. Colleagues share the drafts their organization starts (row-level security,
``rie_org()``). Users are known by their sign-in subject from the first time they sign in
(``AppUser``), so an account admin can pick them. Memberships are dated and never deleted: one
ends, and a user has at most one open at a time. Nothing here is case data.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin

# The same pattern the database checks: lower-case letters, digits and hyphens.
ORGANIZATION_CODE = r"^[a-z0-9][a-z0-9-]{0,62}$"


class AppUser(UUIDPrimaryKeyMixin, Base):
    """Someone who has signed in with a role: their subject, and the username it last came with."""

    __tablename__ = "app_user"
    # A workforce member's sign-in name.
    audit_data_classes = frozenset({"pii"})

    subject: Mapped[str] = mapped_column(String(200), unique=True)  # the IdP's stable id
    username: Mapped[str | None] = mapped_column(String(200))
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Organization(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "organization"
    audit_data_classes = frozenset({"public"})

    code: Mapped[str] = mapped_column(String(64), unique=True)  # set once
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str] = mapped_column(String(200))  # actor ids, never names
    # Deactivated: nobody shares through it any more, and its memberships are ended. Final.
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deactivated_by: Mapped[str | None] = mapped_column(String(200))


class OrganizationMembership(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "organization_membership"
    __table_args__ = (
        # At most one open membership per user: a new draft is stamped with that organization.
        Index(
            "ux_organization_membership_open",
            "subject",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
        ),
        Index("ix_organization_membership_organization", "organization_id"),
    )
    audit_data_classes = frozenset({"pii"})

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organization.id")
    )
    subject: Mapped[str] = mapped_column(String(200), ForeignKey("app_user.subject"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_by: Mapped[str] = mapped_column(String(200))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_by: Mapped[str | None] = mapped_column(String(200))
