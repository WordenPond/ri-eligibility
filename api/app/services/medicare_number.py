"""A person's Medicare Beneficiary Identifier (MBI), recorded by a worker (#50).

T-MSIS needs it on every record of someone on Medicare (docs/architecture/tmsis.md); nothing else
asks for it. It is a person identifier like the SSN: stored only encrypted with a blind index,
through ``PersonService``, one owner each, and never returned.
"""

import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.person import IdentifierType, PersonIdentifier
from app.services.audit import default_audit_log
from app.services.evidence import Provenance
from app.services.identifiers import IdentifierValidationError
from app.services.person import DuplicateIdentifierError, PersonService

MBI = IdentifierType.MEDICARE_MBI


class MedicareNumberError(Exception):
    """Refused: ``kind`` is ``medicare_number_invalid`` or ``medicare_number_in_use``."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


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
        issued again), which keeps its history. Raises ``PersonNotFoundError``."""
        self.people.get(person_id)
        status = VerificationStatus.VERIFIED if verified else VerificationStatus.UNVERIFIED
        provenance = Provenance(source, status, reported_on=today)
        known = self.on_record(person_id, today)
        try:
            if known is not None and self.people.is_value(known, number):
                return Recorded(known, changed=False)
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
            self.session.rollback()
            # This shows that the number is on record, as a search for it would.
            default_audit_log().record(
                AuditAction.SEARCH,
                "person_identifier",
                [],
                subject_person_ids=[person_id],
                data_classes=["pii"],
                fields=[f"value:{MBI.value}"],
            )
            raise MedicareNumberError(
                "medicare_number_in_use",
                "The number is on record for someone else, who may be the same person",
            ) from None
        return Recorded(row, changed=True)
