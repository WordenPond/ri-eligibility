"""Applying online (#20, #42): docs/architecture/apply-online.md.

An applicant files the one application for several programs themself, signed, on the day it is
received in Rhode Island. Their sign-in is linked to the applicant on it only when the filing
recorded them as someone new: a Social Security number given that is on nobody's record yet, and
no link of their own already. Anyone else, a worker checks who they are and gives them a code.

What they save to finish later is theirs alone: one at a time, encrypted, never seen by staff, and
erased once filed or discarded. Nothing here is ever logged but ids.
"""

import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.config import get_settings
from app.core.crypto import FieldCipher
from app.core.logging import get_logger
from app.models.account_link import AccountLink, LinkKind
from app.models.application import ApplicationFiling
from app.models.application_draft import DraftClosed
from app.models.online_application import ApplicationSignature, OwnApplicationDraft
from app.models.person import IdentifierType, PersonIdentifier
from app.schemas.one_application import OneApplicationIn
from app.schemas.online_application import OnlineApplicationIn
from app.services.account_links import ISSUED_FIELDS, AccountLinks
from app.services.audit import audit_rows
from app.services.number_limit import Limit, TooManyNumbersError, count_numbers
from app.services.one_application import Filed, OneApplicationService

log = get_logger(__name__)

SIGNED_FIELDS = ("person_id", "signed_name", "attestation", "language", "signed_by", "signed_at")
LINKED_FIELDS = (*ISSUED_FIELDS, "subject", "linked_at")
SAVED_FIELDS = ("content", "version", "saved_at")
CLOSED_FIELDS = ("content", "closed_at", "closed_as")
# How the numbers on an online filing are marked in the audit log, to be counted apart.
ONLINE = "online_filing"


class TooManyFilingsError(Exception):
    """This sign-in filed as many applications online as it may in a day."""


class TooManyOnlineNumbersError(Exception):
    """This sign-in gave as many Social Security numbers as it may lately: ``retry_after``
    seconds until this filing's would fit, or ``None`` when it has more than ever may."""

    def __init__(self, retry_after: int | None) -> None:
        super().__init__("Too many Social Security numbers given lately")
        self.retry_after = retry_after


class DraftNotFoundError(Exception):
    """None of this sign-in's has this key."""


class DraftClosedError(Exception):
    def __init__(self, closed_as: DraftClosed) -> None:
        super().__init__(closed_as.value)
        self.closed_as = closed_as


class DraftStaleError(Exception):
    """Saved since the version this save started from (in another tab, say)."""


class AnotherDraftError(Exception):
    """This sign-in has another application saved to finish later: one at a time."""


@dataclass(frozen=True)
class FiledOnline:
    """The filing, what was filed (dated the day it was received), and whether this sign-in is
    linked to its applicant."""

    filed: Filed
    body: OneApplicationIn
    linked: bool


def _context(key: uuid.UUID) -> str:
    return f"own_application_draft:{key}"


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _erase(row: OwnApplicationDraft, closed_as: DraftClosed) -> None:
    row.content_ciphertext = None
    row.content_digest = None
    row.closed_at = datetime.now(UTC)
    row.closed_as = closed_as


def close_own(session: Session, key: uuid.UUID | None) -> None:
    """The application saved with this key was filed: erase what was typed, in the filing's own
    transaction. Only the signed-in applicant's own draft: row-level security shows no other."""
    if key is None:
        return
    row = session.get(OwnApplicationDraft, key, with_for_update=True)
    if row is None or row.closed_at is not None:
        return
    _erase(row, DraftClosed.FILED)
    session.flush()
    audit_rows(session, AuditAction.UPDATE, [row], fields=CLOSED_FIELDS)


class OnlineApplications:
    def __init__(self, session: Session, cipher: FieldCipher | None = None) -> None:
        self.session = session
        self.cipher = cipher or FieldCipher()

    # -- filing -------------------------------------------------------------------------

    def file(self, body: OnlineApplicationIn, on: date) -> FiledOnline:
        """File it as of ``on``, signed, or return what the same key already filed. Raises
        ``TooManyFilingsError`` past the day's limit, ``TooManyOnlineNumbersError`` past the
        numbers', and what ``OneApplicationService.submit`` raises."""
        service = OneApplicationService(self.session, close_draft=close_own)
        if self._filed_with(body.submission_key) is None:
            self._within_limit()
            self._count_numbers(body)
        filing = body.as_filed(on)
        filed = service.submit(filing)
        applicant = next(p.person_id for p in filed.out.people if p.ref == body.applicant)
        if not filed.replayed:
            self._sign(filed, applicant, body)
            self._link_if_new(applicant)
            # Read again, with the signature: it is part of what the filing shows.
            filed = service.read(filed.out.filing_id)
        return FiledOnline(filed, filing, self._linked(applicant))

    def _filed_with(self, key: uuid.UUID) -> ApplicationFiling | None:
        return self.session.scalar(
            select(ApplicationFiling).where(ApplicationFiling.submission_key == key)
        )

    def _within_limit(self) -> None:
        # One filing of this sign-in's at a time, so two at once can't both pass the count.
        actor = current_context().actor_id
        self.session.execute(
            select(func.pg_advisory_xact_lock(func.hashtextextended(f"online:{actor}", 0)))
        )
        since = datetime.now(UTC) - timedelta(days=1)
        filed = self.session.scalar(
            select(func.count())
            .select_from(ApplicationFiling)
            .where(ApplicationFiling.created_by == actor)
            .where(ApplicationFiling.created_at >= since)
        )
        if (filed or 0) >= get_settings().online_filings_per_day:
            raise TooManyFilingsError

    def _count_numbers(self, body: OnlineApplicationIn) -> None:
        """Count every Social Security number on the filing before any is compared with the
        records, all of them or none (``app.services.number_limit``). A retry of the same filing
        compares nothing new, so the caller counts only a new one."""
        given = sum(1 for person in body.people if person.ssn is not None)
        if not given:
            return
        settings = get_settings()
        window = timedelta(minutes=settings.online_ssn_window_minutes)
        try:
            count_numbers(
                self.session,
                IdentifierType.SSN,
                Limit(settings.online_ssn_limit, window),
                how_many=given,
                how=ONLINE,
                wait=True,  # this sign-in's filings are one at a time already
            )
        except TooManyNumbersError as refused:
            raise TooManyOnlineNumbersError(refused.retry_after) from None

    def _sign(self, filed: Filed, applicant: uuid.UUID, body: OnlineApplicationIn) -> None:
        signed = body.signature
        row = ApplicationSignature(
            filing_id=filed.out.filing_id,
            person_id=applicant,
            signed_name=signed.name,
            attestation=signed.attestation,
            language=signed.language,
            signed_by=current_context().actor_id,
        )
        self.session.add(row)
        self.session.flush()
        self.session.refresh(row)  # signed_at, from the database
        audit_rows(self.session, AuditAction.CREATE, [row], fields=SIGNED_FIELDS)

    def _link_if_new(self, applicant: uuid.UUID) -> None:
        """Link this sign-in to the applicant only when they are someone new: their number went
        on their record, so it was on nobody else's; and only when the sign-in is not someone on
        record already. Whether a number was on record is never said otherwise."""
        number = self.session.scalar(
            select(func.count())
            .select_from(PersonIdentifier)
            .where(PersonIdentifier.person_id == applicant)
            .where(PersonIdentifier.id_type == IdentifierType.SSN)
        )
        linked = AccountLinks(self.session).mine()
        if not number or any(row.kind is LinkKind.SELF for row in linked):
            return
        now = datetime.now(UTC)
        actor = current_context().actor_id
        row = AccountLink(
            person_id=applicant,
            kind=LinkKind.SELF,
            # Claimed as it is made: no code is ever given, so this one is random and unknown.
            code_digest=self.cipher.blind_index(secrets.token_urlsafe(32), "account_link"),
            expires_at=now,
            issued_by=actor,
            subject=actor,
            linked_at=now,
        )
        self.session.add(row)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [row], fields=LINKED_FIELDS)
        log.info("online_application_linked", person_id=str(applicant))

    def _linked(self, applicant: uuid.UUID) -> bool:
        return any(
            row.kind is LinkKind.SELF and row.person_id == applicant
            for row in AccountLinks(self.session).mine()
        )

    # -- saved to finish later ----------------------------------------------------------

    def draft(self) -> tuple[OwnApplicationDraft, dict[str, Any]] | None:
        """The one this sign-in saved and has not filed or discarded yet, if any."""
        row = self.session.scalar(
            select(OwnApplicationDraft)
            .where(OwnApplicationDraft.created_by == current_context().actor_id)
            .where(OwnApplicationDraft.closed_at.is_(None))
        )
        if row is None or row.content_ciphertext is None:
            return None
        text = self.cipher.decrypt(row.content_ciphertext, _context(row.submission_key))
        return row, json.loads(text)

    def save(
        self, key: uuid.UUID, version: int, content: dict[str, Any]
    ) -> tuple[OwnApplicationDraft, bool]:
        """Save over ``version`` (0: never saved). Returns the row and whether this save changed
        anything: one resent with the same content, after its answer was lost, is no conflict."""
        text = _canonical(content)
        digest = self.cipher.blind_index(text, _context(key))
        row = self._mine(key, lock=True)
        if row is not None and row.closed_as is not None:
            raise DraftClosedError(row.closed_as)
        if row is not None and version != row.version:
            if digest == row.content_digest:
                return row, False
            raise DraftStaleError
        if row is None and version != 0:
            raise DraftNotFoundError
        if row is None:
            # One open at a time: the database's unique index refuses a second (below).
            row = OwnApplicationDraft(
                submission_key=key, created_by=current_context().actor_id, version=0
            )
            self.session.add(row)
        row.content_ciphertext = self.cipher.encrypt(text, _context(key))
        row.content_digest = digest
        row.version += 1
        row.saved_at = datetime.now(UTC)
        try:
            self.session.flush()
        except IntegrityError:
            # Another key started at the same moment, or this key is someone else's.
            self.session.rollback()
            raise AnotherDraftError from None
        action = AuditAction.CREATE if row.version == 1 else AuditAction.UPDATE
        audit_rows(self.session, action, [row], fields=SAVED_FIELDS)
        return row, True

    def discard(self, key: uuid.UUID) -> OwnApplicationDraft:
        """Throw it away: what was typed is erased."""
        row = self._mine(key, lock=True)
        if row is None:
            raise DraftNotFoundError
        if row.closed_as is not None:
            raise DraftClosedError(row.closed_as)
        _erase(row, DraftClosed.DISCARDED)
        self.session.flush()
        audit_rows(self.session, AuditAction.UPDATE, [row], fields=CLOSED_FIELDS)
        return row

    def _mine(self, key: uuid.UUID, *, lock: bool = False) -> OwnApplicationDraft | None:
        row = self.session.get(OwnApplicationDraft, key, with_for_update=lock)
        # Row-level security shows no one else's; said again here all the same.
        if row is None or row.created_by != current_context().actor_id:
            return None
        return row
