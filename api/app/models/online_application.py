"""Applying online (#20, #42): docs/architecture/apply-online.md.

Not evidence. ``ApplicationSignature`` is how an applicant signed what they filed themself: the
name they typed, the attestation they agreed to, when, and with which sign-in (7 CFR 273.2(c)(1);
42 CFR 435.907(f)). ``OwnApplicationDraft`` is what an applicant saved to finish later: one at a
time, encrypted, seen by nobody but the sign-in that saved it, and erased once filed or discarded.
"""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin
from app.db.types import str_enum
from app.models.application_draft import DraftClosed


class SignatureLanguage(StrEnum):
    """The language the attestation was shown in."""

    EN = "en"
    ES = "es"


class SignedAs(StrEnum):
    """Who signed: the applicant, or someone they named to sign for them (42 CFR 435.907(a),
    435.923; 7 CFR 273.2(n)(1))."""

    APPLICANT = "applicant"
    REPRESENTATIVE = "representative"


class ApplicationSignature(Base):
    """Insert-only: one per filing made online."""

    __tablename__ = "application_signature"
    __table_args__ = (
        CheckConstraint("language IN ('en', 'es')", name="language"),
        CheckConstraint("length(btrim(signed_name)) > 0", name="signed_name"),
        CheckConstraint("signed_as IN ('applicant', 'representative')", name="signed_as"),
    )
    # The name typed is the applicant's or their representative's.
    audit_data_classes = frozenset({"pii"})

    filing_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("application_filing.id"), primary_key=True
    )
    # Whose application it is: the filing's applicant, whoever signed.
    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id"), index=True
    )
    signed_name: Mapped[str] = mapped_column(String(200))
    signed_as: Mapped[SignedAs] = mapped_column(
        str_enum(SignedAs, 20), default=SignedAs.APPLICANT, server_default=text("'applicant'")
    )
    # Which wording of the attestation was agreed to (``ATTESTATIONS``); a changed wording is a
    # new one, never an edit.
    attestation: Mapped[str] = mapped_column(String(20))
    language: Mapped[SignatureLanguage] = mapped_column(str_enum(SignatureLanguage, 2))
    signed_by: Mapped[str] = mapped_column(String(200))  # the sign-in, never a name
    signed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )

    @property
    def id(self) -> uuid.UUID:
        """The audit log names rows by ``id``."""
        return self.filing_id


class OwnApplicationDraft(CreatedAtMixin, Base):
    __tablename__ = "own_application_draft"
    __table_args__ = (
        # One open at a time for each sign-in.
        Index(
            "uq_own_application_draft_open",
            "created_by",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
        CheckConstraint(
            "(closed_at IS NULL) = (content_ciphertext IS NOT NULL)"
            " AND (closed_at IS NULL) = (content_digest IS NOT NULL)"
            " AND (closed_at IS NULL) = (closed_as IS NULL)",
            name="erased_once_closed",
        ),
        CheckConstraint(
            "closed_as IS NULL OR closed_as IN ('filed', 'discarded')", name="closed_as"
        ),
    )
    # What was typed may say who is disabled or pregnant.
    audit_data_classes = frozenset({"pii", "phi"})

    # The form's submission_key: filing with it closes the draft.
    submission_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    created_by: Mapped[str] = mapped_column(String(200))  # the sign-in, never a name
    # Encrypted with the PII key (FieldCipher), bound to this draft; none once closed.
    content_ciphertext: Mapped[str | None] = mapped_column(Text)
    # An HMAC of the content (blind index key), to tell a resent save from a newer one.
    content_digest: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer)
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_as: Mapped[DraftClosed | None] = mapped_column(str_enum(DraftClosed, 10))

    @property
    def id(self) -> uuid.UUID:
        """The audit log names rows by ``id``."""
        return self.submission_key
