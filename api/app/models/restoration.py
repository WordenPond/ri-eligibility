"""A record of whether SNAP benefits lost in a past month are restored, and how much (#171):
docs/architecture/snap-restoration.md.

7 CFR 273.17(h); 218-RICR-20-00-1 section 1.19(J) ask the agency to keep an "accounting system"
that documents how a restored amount was worked out and why. ``restoration`` is that record: one
row per month a worker asked to check, insert-only like a determination. It never grants
eligibility and never changes a certification period; it only says what is owed for a month
already decided, and ties that to the two determinations compared to find it out.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Numeric, String, func, text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin


class RestorationRecord(UUIDPrimaryKeyMixin, Base):
    """One month a worker asked to check for lost benefits, and what was found.

    ``original_determination_id`` is the decision that governed the month as it actually stood;
    null if no decision ever covered it. ``correct_determination_id`` is a fresh run of
    ``snap.eligibility`` for the same month, with all the evidence now on record (#171): it is
    what should have been paid, not a real decision, and grants no eligibility.

    ``restorable`` is false when the household was at fault (218-RICR-20-00-1 section 1.19(D)),
    when the amount lost was before the lookback period, or when the two determinations agree.
    ``restored_amount`` is the correct allotment less the actual one, never negative, and is
    always 0 when ``restorable`` is false.

    ``demo`` is true when either determination used a figure nobody has reviewed yet (only
    possible in DEMO MODE, #136): the check is then for good, and restores nothing for real,
    whatever ``restorable`` says. The notice marks it the same way a determination's does."""

    __tablename__ = "restoration"
    # Everyone's facts were read to work out the correct amount.
    audit_data_classes = frozenset({"pii", "phi"})

    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("application.id"), index=True
    )
    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id"), index=True
    )
    other_person_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), default=list, server_default=text("'{}'")
    )
    benefit_month: Mapped[date] = mapped_column()
    original_determination_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("determination.id")
    )
    correct_determination_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("determination.id")
    )
    actual_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    correct_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    restorable: Mapped[bool] = mapped_column(Boolean)
    restored_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    # Why: "agency_error", "reversed_disqualification", "late_on_reported_change",
    # "household_fault", "outside_lookback", or "no_difference".
    reason: Mapped[str] = mapped_column(String(30))
    # The requested restoration or discovery date the lookback was counted from (273.17(a)(1)).
    counted_from: Mapped[date] = mapped_column()
    # The lookback parameter's value when this was checked, so the notice can name it unchanged.
    lookback_months: Mapped[int] = mapped_column()
    # Either determination used a figure nobody has reviewed yet (#136): never real, for good.
    demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str] = mapped_column(String(200))  # actor id, never a name


__all__ = ["RestorationRecord"]
