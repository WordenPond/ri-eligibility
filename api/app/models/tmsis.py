"""The State's numbers for people and cases reported to CMS in T-MSIS (#50):
docs/architecture/tmsis.md.

T-MSIS keys every record of the Eligible file on MSIS-IDENTIFICATION-NUM, a state-assigned id of
at most 20 characters (ELG019), and names each eligibility record's case in MSIS-CASE-NUM, at most
12 (ELG083); our 36-character ids fit neither. A person or case gets one the first time it is
reported, and keeps it: a row is never changed or deleted.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin

# "C" and eleven digits from its own sequence: 12 characters.
CASE_NUMBER = text("'C' || lpad(nextval('msis_case_number_seq')::text, 11, '0')")
# "RI" and ten digits from the sequence: 12 characters, never 9 digits alone (never an SSN).
MSIS_NUMBER = text("'RI' || lpad(nextval('msis_number_seq')::text, 10, '0')")


class MsisId(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "msis_id"
    __table_args__ = (
        UniqueConstraint("person_id", name="uq_msis_id_person_id"),
        UniqueConstraint("number", name="uq_msis_id_number"),
    )
    person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("person.id"))
    number: Mapped[str] = mapped_column(String(20), server_default=MSIS_NUMBER)
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class MsisCase(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "msis_case"
    __table_args__ = (
        UniqueConstraint("case_id", name="uq_msis_case_case_id"),
        UniqueConstraint("number", name="uq_msis_case_number"),
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("eligibility_case.id")
    )
    number: Mapped[str] = mapped_column(String(12), server_default=CASE_NUMBER)
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
