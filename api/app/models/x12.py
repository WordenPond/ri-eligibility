"""Managed care plans and the X12 834 files sent to them (#51): docs/architecture/x12-834.md.

``managed_care_plan``: each plan the State contracts with, by the number a person's
``managed_care_enrollment`` fact names; kept by policy administrators. ``x12_interchange``: each
834 file made, numbered for its ISA, GS and ST control numbers (insert-only). ``x12_834_member``:
what one file told the plan about one person, so that the next change file sends only what
changed since (insert-only).
"""

import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin

CONTROL_NUMBER = text("nextval('x12_control_number_seq')")


class ManagedCarePlan(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "managed_care_plan"
    __table_args__ = (UniqueConstraint("plan_id", name="uq_managed_care_plan_plan_id"),)
    plan_id: Mapped[str] = mapped_column(String(12))
    name: Mapped[str] = mapped_column(String(60))
    # The plan's federal employer identification number, 99-9999999 (loop 1000B N104).
    fein: Mapped[str] = mapped_column(String(10))
    # Who the plan is in the envelope (ISA08, GS03): assigned by the State.
    trading_partner_id: Mapped[str] = mapped_column(String(15))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class X12Interchange(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "x12_interchange"
    __table_args__ = (UniqueConstraint("control_number", name="uq_x12_interchange_control_number"),)
    control_number: Mapped[int] = mapped_column(Integer, server_default=CONTROL_NUMBER)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("managed_care_plan.id")
    )
    kind: Mapped[str] = mapped_column(String(24))
    # The day the file reports on: a daily file's day, or a monthly file's first day.
    covers: Mapped[date] = mapped_column(Date)
    made_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class X12Member(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "x12_834_member"
    interchange_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("x12_interchange.id"), index=True
    )
    person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("person.id"))
    # The INS03 maintenance type sent: 021 add, 001 change, 024 delete, 030 verify.
    maintenance: Mapped[str] = mapped_column(String(3))
    pay_level: Mapped[str | None] = mapped_column(String(4))
    starts: Mapped[date] = mapped_column(Date)
    ends: Mapped[date | None] = mapped_column(Date)
    msis_number: Mapped[str] = mapped_column(String(20))
    address_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("address.id")
    )
