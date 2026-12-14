"""The audit log (#19): one row per audited action, never a data value.

Range-partitioned by month on ``occurred_at`` and append-only. ``seq``, ``prev_hash`` and
``hash`` are assigned by the ``rie_audit_chain`` trigger: each row's hash covers its content
and the previous row's hash, so any edit or removal inside the chain shows up in
``rie_audit_verify()``.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    FetchedValue,
    Index,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import ARRAY, INET, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.audit import ActorType, AuditAction, Outcome, Purpose
from app.db.base import Base
from app.db.types import str_enum


class AuditEvent(Base):
    __tablename__ = "audit_event"
    __table_args__ = (
        CheckConstraint(
            "purpose <> 'break_the_glass' OR coalesce(length(trim(reason)), 0) > 0",
            name="break_the_glass_reason",
        ),
        Index("ix_audit_event_subject", "subject_person_ids", postgresql_using="gin"),
        Index("ix_audit_event_resource", "resource_ids", postgresql_using="gin"),
        Index("ix_audit_event_actor", "actor_id", "occurred_at"),
        {"postgresql_partition_by": "RANGE (occurred_at)"},
    )

    # Assigned by the rie_audit_chain trigger, like prev_hash and hash.
    seq: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=False, server_default=FetchedValue()
    )
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), default=uuid.uuid4)
    actor_id: Mapped[str] = mapped_column(String(200))
    actor_type: Mapped[ActorType] = mapped_column(str_enum(ActorType))
    on_behalf_of: Mapped[str | None] = mapped_column(String(200))
    action: Mapped[AuditAction] = mapped_column(str_enum(AuditAction))
    purpose: Mapped[Purpose] = mapped_column(str_enum(Purpose))
    reason: Mapped[str | None] = mapped_column(Text)
    resource_type: Mapped[str] = mapped_column(String(64))
    resource_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)))
    subject_person_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)))
    data_classes: Mapped[list[str]] = mapped_column(ARRAY(String(20)))
    fields: Mapped[list[str]] = mapped_column(ARRAY(String(64)))
    outcome: Mapped[Outcome] = mapped_column(str_enum(Outcome))
    request_id: Mapped[str | None] = mapped_column(String(64))
    client_ip: Mapped[str | None] = mapped_column(INET)
    prev_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    hash: Mapped[bytes] = mapped_column(LargeBinary, server_default=FetchedValue())
