"""Person identity service: people, identifiers (encrypted), and MPI identity links.

Callers own the transaction (nothing here commits). Plaintext identifiers exist only in
memory: they are normalized, encrypted with context binding, indexed with a keyed HMAC, and
the plaintext is discarded. Reading one back goes through :meth:`PersonService.reveal_identifier`,
the single choke point that audit logging (#19) will instrument.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.config import get_settings
from app.core.crypto import FieldCipher
from app.core.logging import get_logger
from app.models.account_link import AccountLink
from app.models.person import (
    IdentifierType,
    IdentityLink,
    MatchMethod,
    NameUse,
    Person,
    PersonDemographic,
    PersonIdentifier,
    PersonName,
    PersonStatus,
    SexAtBirth,
)
from app.services.audit import audit_rows, default_audit_log
from app.services.evidence import EvidenceRepository, Provenance
from app.services.identifiers import last4, normalize

log = get_logger(__name__)
# What ending a sign-in link changes: never who it was, nor its code.
LINK_ENDED_FIELDS = ("ended_at", "ended_by")


class PersonError(Exception):
    pass


class PersonNotFoundError(PersonError):
    pass


class DuplicateIdentifierError(PersonError):
    """The identifier already belongs to a different person for an overlapping period.

    Raised from a failed flush: the caller must roll back, then resolve via the MPI.
    """


class MergeError(PersonError):
    pass


@dataclass(frozen=True)
class NameIn:
    given_name: str
    family_name: str
    middle_name: str | None = None
    suffix: str | None = None
    name_use: NameUse = NameUse.LEGAL


@dataclass(frozen=True)
class DemographicsIn:
    date_of_birth: date
    sex_at_birth: SexAtBirth
    gender_identity: str | None = None
    race: list[str] = field(default_factory=list)
    ethnicity: list[str] = field(default_factory=list)
    preferred_language: str = "en"
    needs_interpreter: bool = False


def identifier_context(person_id: uuid.UUID, id_type: IdentifierType) -> str:
    """Associated data binding a ciphertext to one person's identifier slot."""
    return f"person_identifier|{person_id}|{id_type.value}"


class PersonService:
    def __init__(
        self,
        session: Session,
        cipher: FieldCipher | None = None,
        *,
        allow_synthetic: bool | None = None,
    ) -> None:
        self.session = session
        self.cipher = cipher or FieldCipher()
        self.allow_synthetic = (
            get_settings().allow_synthetic_identifiers
            if allow_synthetic is None
            else allow_synthetic
        )
        self.names = EvidenceRepository(session, PersonName)
        self.demographics = EvidenceRepository(session, PersonDemographic)
        self.identifiers = EvidenceRepository(session, PersonIdentifier)

    # -- people -------------------------------------------------------------------------

    def create_person(
        self,
        provenance: Provenance,
        valid_from: date,
        name: NameIn,
        demographics: DemographicsIn,
    ) -> Person:
        person = Person(status=PersonStatus.ACTIVE)
        self.session.add(person)
        self.session.flush()
        self.add_name(person.id, provenance, valid_from, name)
        self.demographics.record(
            provenance,
            valid_from,
            person_id=person.id,
            date_of_birth=demographics.date_of_birth,
            sex_at_birth=demographics.sex_at_birth,
            gender_identity=demographics.gender_identity,
            race=list(demographics.race),
            ethnicity=list(demographics.ethnicity),
            preferred_language=demographics.preferred_language,
            needs_interpreter=demographics.needs_interpreter,
        )
        audit_rows(self.session, AuditAction.CREATE, [person])
        log.info("person_created", person_id=str(person.id))
        return person

    def add_name(
        self, person_id: uuid.UUID, provenance: Provenance, valid_from: date, name: NameIn
    ) -> PersonName:
        return self.names.record(
            provenance,
            valid_from,
            person_id=person_id,
            name_use=name.name_use,
            given_name=name.given_name.strip(),
            middle_name=name.middle_name,
            family_name=name.family_name.strip(),
            suffix=name.suffix,
        )

    def get(self, person_id: uuid.UUID) -> Person:
        person = self.session.get(Person, person_id)
        if person is None:
            raise PersonNotFoundError(str(person_id))
        return person

    def resolve(self, person_id: uuid.UUID) -> Person:
        """Follow merges to the surviving record."""
        person = self.get(person_id)
        seen = {person.id}
        while person.merged_into_person_id is not None:
            person = self.get(person.merged_into_person_id)
            if person.id in seen:  # pragma: no cover - prevented by merge()
                raise MergeError("merge cycle detected")
            seen.add(person.id)
        return person

    def records_of(self, person_id: uuid.UUID) -> set[uuid.UUID]:
        """This person's record and every one that was merged into it, directly or not."""
        found, new = {person_id}, {person_id}
        while new:
            merged = select(Person.id).where(Person.merged_into_person_id.in_(new))
            new = set(self.session.scalars(merged)) - found
            found |= new
        return found

    # -- identifiers --------------------------------------------------------------------

    def add_identifier(
        self,
        person_id: uuid.UUID,
        id_type: IdentifierType,
        raw_value: str,
        provenance: Provenance,
        valid_from: date,
        *,
        issuer: str | None = None,
    ) -> PersonIdentifier:
        canonical = normalize(id_type, raw_value, allow_synthetic=self.allow_synthetic)
        with self._one_owner(id_type):
            row = self.identifiers.record(
                provenance,
                valid_from,
                person_id=person_id,
                id_type=id_type,
                issuer=issuer,
                **self._stored(person_id, id_type, canonical),
            )
        log.info("identifier_added", person_id=str(person_id))
        return row

    def correct_sex_at_birth(
        self, person_id: uuid.UUID, sex: SexAtBirth, provenance: Provenance
    ) -> PersonDemographic:
        """Record the person's sex assigned at birth, as a correction of what was on record
        (it was always so). The same answer again changes nothing. ``PersonNotFoundError`` when
        nothing about them is on record."""
        rows = self.demographics.as_of(date.max, where=(PersonDemographic.person_id == person_id,))
        if not rows:
            raise PersonNotFoundError(str(person_id))
        row = rows[0]
        if row.sex_at_birth is sex:
            return row
        return self.demographics.correct(row.fact_id, provenance, sex_at_birth=sex)

    def correct_identifier(
        self, row: PersonIdentifier, raw_value: str, provenance: Provenance
    ) -> PersonIdentifier:
        """Replace a value that was recorded wrongly, or say what shows that it is right."""
        canonical = normalize(row.id_type, raw_value, allow_synthetic=self.allow_synthetic)
        with self._one_owner(row.id_type):
            return self.identifiers.correct(
                row.fact_id, provenance, **self._stored(row.person_id, row.id_type, canonical)
            )

    def is_value(self, row: PersonIdentifier, raw_value: str) -> bool:
        """Whether ``raw_value`` is what is on record, without decrypting that."""
        canonical = normalize(row.id_type, raw_value, allow_synthetic=self.allow_synthetic)
        return self.cipher.blind_index(canonical, row.id_type.value) == row.value_blind_index

    def _stored(
        self, person_id: uuid.UUID, id_type: IdentifierType, canonical: str
    ) -> dict[str, Any]:
        return {
            "value_ciphertext": self.cipher.encrypt(
                canonical, identifier_context(person_id, id_type)
            ),
            "value_blind_index": self.cipher.blind_index(canonical, id_type.value),
            "last4": last4(canonical),
        }

    @staticmethod
    @contextmanager
    def _one_owner(id_type: IdentifierType) -> Iterator[None]:
        try:
            yield
        except IntegrityError as exc:
            if "ex_person_identifier_value_unique" in str(exc.orig):
                raise DuplicateIdentifierError(
                    f"{id_type.value} already belongs to another person"
                ) from exc
            raise

    def find_people_by_identifier(
        self, id_type: IdentifierType, raw_value: str, on: date | None = None
    ) -> list[Person]:
        """Exact-match lookup via the blind index (no decryption)."""
        canonical = normalize(id_type, raw_value, allow_synthetic=self.allow_synthetic)
        rows = self.identifiers.as_of(
            on or date.today(),
            id_type=id_type,
            value_blind_index=self.cipher.blind_index(canonical, id_type.value),
        )
        # Searching by an identifier is audited even when nothing matches.
        default_audit_log().record(
            AuditAction.SEARCH,
            "person_identifier",
            [r.id for r in rows],
            subject_person_ids=[r.person_id for r in rows],
            data_classes=["pii"],
            fields=[f"value:{id_type.value}"],
        )
        return [self.get(r.person_id) for r in rows]

    def identifier_taken(
        self, id_type: IdentifierType, raw_value: str, on: date | None = None
    ) -> bool:
        """Is the identifier on anyone's record, whether or not the caller may see whose? Says
        no more than that, so it is safe for a scoped caller, such as an assister filing an
        application: an identifier stays its one owner's (#20)."""
        canonical = normalize(id_type, raw_value, allow_synthetic=self.allow_synthetic)
        taken = bool(
            self.session.scalar(
                select(
                    func.rie_identifier_taken(
                        id_type.value,
                        self.cipher.blind_index(canonical, id_type.value),
                        on or date.today(),
                    )
                )
            )
        )
        # Asking is a search, audited even when nothing matches; it names nobody.
        default_audit_log().record(
            AuditAction.SEARCH,
            "person_identifier",
            [],
            data_classes=["pii"],
            fields=[f"value:{id_type.value}"],
        )
        return taken

    def reveal_identifier(self, row: PersonIdentifier) -> str:
        """Decrypt an identifier: the only path to plaintext, and always audited."""
        audit_rows(self.session, AuditAction.REVEAL, [row], fields=["value"])
        return self._decrypt(row)

    def _decrypt(self, row: PersonIdentifier) -> str:
        return self.cipher.decrypt(
            row.value_ciphertext, identifier_context(row.person_id, row.id_type)
        )

    def rotate_identifier(self, row: PersonIdentifier) -> PersonIdentifier | None:
        """Re-encrypt under the active key if needed. Returns the new version, or None."""
        if not self.cipher.needs_rotation(row.value_ciphertext):
            return None
        plaintext = self._decrypt(row)  # never leaves the server; the update is audited
        return self.identifiers.correct(
            row.fact_id,
            Provenance(
                source=row.source,
                verification_status=row.verification_status,
                reported_by_person_id=row.reported_by_person_id,
                reported_on=row.reported_on,
                change_reason="key rotation",
            ),
            value_ciphertext=self.cipher.encrypt(
                plaintext, identifier_context(row.person_id, row.id_type)
            ),
        )

    # -- master person index ------------------------------------------------------------

    def link(
        self,
        source_system: str,
        source_record_id: str,
        person_id: uuid.UUID,
        method: MatchMethod,
        score: float | None = None,
    ) -> IdentityLink:
        link = IdentityLink(
            source_system=source_system,
            source_record_id=source_record_id,
            person_id=self.resolve(person_id).id,
            match_method=method,
            match_score=score,
        )
        self.session.add(link)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [link])
        return link

    def active_link(self, source_system: str, source_record_id: str) -> IdentityLink | None:
        return self.session.scalars(
            select(IdentityLink).where(
                IdentityLink.source_system == source_system,
                IdentityLink.source_record_id == source_record_id,
                IdentityLink.unlinked_at.is_(None),
            )
        ).one_or_none()

    def unlink(self, link: IdentityLink, reason: str) -> None:
        link.unlinked_at = self.session.scalar(select(func.now()))
        link.unlink_reason = reason
        self.session.flush()
        audit_rows(self.session, AuditAction.UPDATE, [link])

    def merge(self, duplicate_id: uuid.UUID, survivor_id: uuid.UUID, reason: str) -> Person:
        """Mark ``duplicate`` as merged into ``survivor`` and re-point its active links.

        Evidence stays on the duplicate (history is never rewritten); readers resolve to the
        survivor via :meth:`resolve`. Reversible with :meth:`unmerge`, except that it ends every
        sign-in linked to either record, as themself or as a representative (decisions of
        2026-12-28, account-links.md): a merged record counts as the same person, so a link made
        for one of them would otherwise reach the other's whole case. Whoever is that person, or
        acts for them, asks a worker for a new code.
        """
        duplicate = self.get(duplicate_id)
        survivor = self.resolve(survivor_id)
        if duplicate.status is PersonStatus.MERGED:
            raise MergeError("record is already merged")
        if survivor.id == duplicate.id:
            raise MergeError("cannot merge a record into itself")
        links = self.session.scalars(
            select(IdentityLink).where(
                IdentityLink.person_id == duplicate.id, IdentityLink.unlinked_at.is_(None)
            )
        ).all()
        for old in links:
            self.unlink(old, f"merged: {reason}")
            self.link(old.source_system, old.source_record_id, survivor.id, MatchMethod.MANUAL)
        self._end_account_links(self.records_of(duplicate.id) | self.records_of(survivor.id))
        self.session.execute(
            update(Person)
            .where(Person.id == duplicate.id)
            .values(status=PersonStatus.MERGED, merged_into_person_id=survivor.id)
        )
        self.session.expire(duplicate)
        audit_rows(self.session, AuditAction.UPDATE, [duplicate, survivor])
        log.info("person_merged", duplicate_id=str(duplicate.id), survivor_id=str(survivor.id))
        return survivor

    def _end_account_links(self, people: set[uuid.UUID]) -> None:
        """End every link of these records still in force, of any kind, claimed or waiting."""
        found = self.session.scalars(
            select(AccountLink).where(
                AccountLink.person_id.in_(people), AccountLink.ended_at.is_(None)
            )
        ).all()
        if not found:
            return
        now, actor = self.session.scalar(select(func.now())), current_context().actor_id
        for row in found:
            row.ended_at, row.ended_by = now, actor
        self.session.flush()
        audit_rows(self.session, AuditAction.UPDATE, list(found), fields=LINK_ENDED_FIELDS)

    def unmerge(self, duplicate_id: uuid.UUID, reason: str) -> Person:
        """Undo a merge: restore the record and move back links that came from it."""
        duplicate = self.get(duplicate_id)
        if duplicate.merged_into_person_id is None:
            raise MergeError("record is not merged")
        survivor_id = duplicate.merged_into_person_id
        # Restore first, so re-linking does not resolve back to the survivor.
        self.session.execute(
            update(Person)
            .where(Person.id == duplicate_id)
            .values(status=PersonStatus.ACTIVE, merged_into_person_id=None)
        )
        self.session.expire(duplicate)
        moved_from_duplicate = self.session.scalars(
            select(IdentityLink).where(
                IdentityLink.person_id == duplicate_id,
                IdentityLink.unlink_reason.like("merged:%"),
            )
        ).all()
        for original in moved_from_duplicate:
            current = self.active_link(original.source_system, original.source_record_id)
            if current is not None and current.person_id == survivor_id:
                self.unlink(current, f"unmerged: {reason}")
                self.link(
                    original.source_system,
                    original.source_record_id,
                    duplicate_id,
                    MatchMethod.MANUAL,
                )
        restored = self.get(duplicate_id)
        audit_rows(self.session, AuditAction.UPDATE, [restored])
        log.info("person_unmerged", person_id=str(duplicate_id))
        return restored
