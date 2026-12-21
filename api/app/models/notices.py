"""A record that a household was given the notice of a determination (#130).

A notice is written from a [determination](../../docs/architecture/snap-notice.md) each time
someone asks, and nothing was kept of whether the household ever got it. This table records each
giving: which determination, in which language and wording version, when, how, and by whom. It is
**insert-only** (``rie_immutable_guard``); a giving is never changed or taken back, so a later
correction of a name or figure never rewrites what a household was told.

What was given stays reproducible: the notice is rendered from the determination, which pins the
day of the decision and so the wording version in force then, and that version is stored here as a
durable record of exactly which words went out.

``person_id`` is who applied and ``other_person_ids`` is everyone else on the application, copied
from the determination so the audit log names the whole household whose notice this is.
"""

import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, Integer, String, func, text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.db.types import str_enum


class DeliveryMethod(StrEnum):
    """How a notice was handed over. Sending (#44) will add more ways."""

    IN_PERSON = "in_person"  # given by hand
    BY_MAIL = "by_mail"


class NoticeDelivery(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "notice_delivery"
    # The notice is about a household; naming it can reveal who was on an application.
    audit_data_classes = frozenset({"pii", "phi"})

    determination_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("determination.id"), index=True
    )
    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id"), index=True
    )
    other_person_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), default=list, server_default=text("'{}'")
    )
    language: Mapped[str] = mapped_column(String(5))
    wording_version: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20))  # as in NoticeOut: approval, denial, ...
    method: Mapped[DeliveryMethod] = mapped_column(str_enum(DeliveryMethod, 20))
    given_on: Mapped[date] = mapped_column()  # the day the household was given it
    # From when the notice says that benefits change. None for an approval or a denial.
    effective_on: Mapped[date | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str] = mapped_column(String(200))  # actor id, never a name
    # Given to this authorized representative, as their copy (#42): the designation's lineage.
    # None when given to the household itself.
    representative_lineage_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


__all__ = ["DeliveryMethod", "NoticeDelivery"]
