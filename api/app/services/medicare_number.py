"""A person's Medicare Beneficiary Identifier (MBI), recorded by a worker (#50).

T-MSIS needs it on every record of someone on Medicare (docs/architecture/tmsis.md); nothing else
asks for it. It is a person identifier like the SSN: stored only encrypted with a blind index,
through ``PersonService``, one owner each, and never returned.
"""

import time
import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.person import IdentifierType, PersonIdentifier
from app.services.evidence import Provenance
from app.services.identifiers import IdentifierValidationError
from app.services.number_limit import BusyError, Limit, TooManyNumbersError, count_a_number
from app.services.person import DuplicateIdentifierError, PersonService

log = get_logger(__name__)
MBI = IdentifierType.MEDICARE_MBI
# The same user giving two at once: the second tries again, in a transaction of its own.
TRIES, WAIT_SECONDS = 20, 0.1


class MedicareNumberError(Exception):
    """Refused: ``kind`` is ``medicare_number_invalid``, ``medicare_number_in_use``,
    ``too_many_numbers`` (with ``retry_after`` seconds) or ``being_changed``."""

    def __init__(self, kind: str, message: str, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.kind, self.retry_after = kind, retry_after


@dataclass(frozen=True)
class Recorded:
    row: PersonIdentifier
    changed: bool  # False when the same number was already on record


class MedicareNumbers:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.people = PersonService(session)

    def on_record(self, person_id: uuid.UUID, on: date) -> PersonIdentifier | None:
        rows = self.people.identifiers.as_of(
            on, where=(PersonIdentifier.person_id == person_id,), id_type=MBI
        )
        return rows[0] if rows else None

    def record(
        self,
        person_id: uuid.UUID,
        number: str,
        source: EvidenceSource,
        verified: bool,
        today: date,
    ) -> Recorded:
        """Record ``number`` as the person's MBI from ``today``. The same number again changes
        nothing; another one replaces what is on record (a number given wrongly, or one CMS
        issued again), which keeps its history. Any other number counts against the user's
        limit before it is compared with every record (``app.services.number_limit``). Raises
        ``PersonNotFoundError``; the caller rolls back on ``MedicareNumberError``."""
        for _ in range(TRIES):
            try:
                return self._record(person_id, number, source, verified, today)
            except BusyError:
                self.session.rollback()
                time.sleep(WAIT_SECONDS)
        message = "Another Medicare number is being recorded by you right now. Try again"
        raise MedicareNumberError("being_changed", message)

    def _record(
        self,
        person_id: uuid.UUID,
        number: str,
        source: EvidenceSource,
        verified: bool,
        today: date,
    ) -> Recorded:
        self.people.get(person_id)
        status = VerificationStatus.VERIFIED if verified else VerificationStatus.UNVERIFIED
        provenance = Provenance(source, status, reported_on=today)
        known = self.on_record(person_id, today)
        # Compared with this person's own number only: that says nothing about anyone else.
        if known is not None and self.people.is_value(known, number):
            return Recorded(known, changed=False)
        settings = get_settings()
        window = timedelta(minutes=settings.mbi_answer_window_minutes)
        try:
            count_a_number(self.session, MBI, person_id, Limit(settings.mbi_answer_limit, window))
        except TooManyNumbersError as refused:
            log.warning("medicare_number.limited", person_id=str(person_id))
            message = "Too many Medicare numbers given lately. Try again later"
            assert refused.retry_after is not None  # noqa: S101 (one number at a time)
            raise MedicareNumberError("too_many_numbers", message, refused.retry_after) from None
        try:
            row = (
                self.people.correct_identifier(known, number, provenance)
                if known is not None
                else self.people.add_identifier(person_id, MBI, number, provenance, today)
            )
        except IdentifierValidationError:
            raise MedicareNumberError(
                "medicare_number_invalid", "Not a Medicare Beneficiary Identifier"
            ) from None
        except DuplicateIdentifierError:
            # This shows that the number is on record, as the search counted above does.
            raise MedicareNumberError(
                "medicare_number_in_use",
                "The number is on record for someone else, who may be the same person",
            ) from None
        return Recorded(row, changed=True)
