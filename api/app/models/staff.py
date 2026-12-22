"""Who the staff are (ADR 0011): one row per staff sign-in, so the audit log's actor ids have a
name on the supervisor's dashboard. docs/architecture/worker-activity.md.

Not evidence and about nobody applying: the username, roles and when last seen are updated in
place, and a row is never deleted, so an actor id keeps its name as long as the log is kept.
"""

from datetime import datetime

from sqlalchemy import ARRAY, DateTime, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin


class StaffMember(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "staff_member"
    __table_args__ = (UniqueConstraint("actor_id", name="uq_staff_member_actor_id"),)
    actor_id: Mapped[str] = mapped_column(String(200))  # the identity provider's stable id
    username: Mapped[str | None] = mapped_column(String(200))
    roles: Mapped[list[str]] = mapped_column(ARRAY(String(40)))  # staff roles at the latest sign-in
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
