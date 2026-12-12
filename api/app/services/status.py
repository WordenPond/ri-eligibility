"""Record and read status evidence (#15). Callers own the transaction.

Checks here cover what a constraint cannot (another person's record, encryption, formats).
Eligibility meaning (qualified non-citizen, five-year bar, SNAP disability) is for rules.
"""

import re
import uuid
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any, cast

from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.core.crypto import FieldCipher
from app.core.logging import get_logger
from app.facts import REGISTRY, FactTypeRegistry
from app.models.financial import Frequency
from app.models.person import Person
from app.models.status import (
    CITIZEN_STATUSES,
    EMPLOYMENT_COVERAGE_TYPES,
    CoverageType,
    DisabilityFact,
    DisabilitySource,
    DisabilityType,
    FacilityType,
    ImmigrationDocumentType,
    ImmigrationStatus,
    ImmigrationStatusFact,
    InstitutionalStay,
    MedicareEntitlement,
    MedicarePart,
    OtherCoverage,
)
from app.services.audit import audit_rows
from app.services.evidence import EvidenceRepository, Provenance

log = get_logger(__name__)

SAVE_CASE_RE = re.compile(r"^[0-9]{13}[A-Z]{2}$")  # SAVE case verification number
PLAN_ID_RE = re.compile(r"^[EHRS][0-9]{4}-[0-9]{3}$")  # contract-PBP, e.g. S1234-001
NPI_RE = re.compile(r"^[0-9]{10}$")
NONCITIZEN_DOCUMENTS = frozenset(ImmigrationDocumentType) - {
    ImmigrationDocumentType.US_PASSPORT,
    ImmigrationDocumentType.BIRTH_CERTIFICATE,
    ImmigrationDocumentType.NATURALIZATION_CERTIFICATE,
    ImmigrationDocumentType.CITIZENSHIP_CERTIFICATE,
}


class StatusError(ValueError):
    """Input that can never be valid. Messages never include document or policy numbers."""


def document_context(lineage_id: uuid.UUID) -> str:
    return f"immigration_status|{lineage_id}|document_number"


def policy_context(lineage_id: uuid.UUID) -> str:
    return f"other_coverage|{lineage_id}|policy_number"


def _canonical_number(value: str, label: str) -> str:
    canonical = re.sub(r"[\s-]", "", value).upper()
    if not canonical.isalnum() or not 4 <= len(canonical) <= 34:
        raise StatusError(f"{label} must be 4 to 34 letters or digits")
    return canonical


def _attrs(
    registry: FactTypeRegistry, typed: tuple[str, Mapping[str, Any]] | None
) -> dict[str, Any]:
    if typed is None:
        return {"attributes_type": None, "attributes_version": None, "attributes": {}}
    ft, clean = registry.validate(typed[0], dict(typed[1]))
    return {"attributes_type": ft.code, "attributes_version": ft.version, "attributes": clean}


class StatusEvidence:
    def __init__(
        self,
        session: Session,
        cipher: FieldCipher | None = None,
        registry: FactTypeRegistry = REGISTRY,
    ) -> None:
        self.session = session
        self.cipher = cipher or FieldCipher()
        self.registry = registry
        self.immigration = EvidenceRepository(session, ImmigrationStatusFact)
        self.disability = EvidenceRepository(session, DisabilityFact)
        self.medicare = EvidenceRepository(session, MedicareEntitlement)
        self.coverage = EvidenceRepository(session, OtherCoverage)
        self.stays = EvidenceRepository(session, InstitutionalStay)

    def _person_exists(self, person_id: uuid.UUID, label: str) -> None:
        if self.session.get(Person, person_id) is None:
            raise StatusError(f"{label} does not exist")

    # -- immigration --------------------------------------------------------------------

    def record_immigration_status(
        self,
        person_id: uuid.UUID,
        status: ImmigrationStatus,
        provenance: Provenance,
        valid_from: date,
        valid_to: date | None = None,
        *,
        status_granted_on: date | None = None,
        entry_date: date | None = None,
        prior_status: ImmigrationStatus | None = None,
        document_type: ImmigrationDocumentType | None = None,
        document_number: str | None = None,
        document_expires_on: date | None = None,
        save_case_number: str | None = None,
        military_connection: bool = False,
        qualifying_quarters: int | None = None,
        sponsor_person_id: uuid.UUID | None = None,
        attributes: tuple[str, Mapping[str, Any]] | None = None,
    ) -> ImmigrationStatusFact:
        citizen = status in CITIZEN_STATUSES
        if citizen and (prior_status or sponsor_person_id or save_case_number):
            raise StatusError("citizens and nationals have no prior status, sponsor or SAVE case")
        if citizen and document_type in NONCITIZEN_DOCUMENTS:
            raise StatusError("that document does not prove citizenship")
        if not citizen and document_type is not None and document_type not in NONCITIZEN_DOCUMENTS:
            raise StatusError("that document is for citizens")
        if prior_status is not None and (
            status is not ImmigrationStatus.LAWFUL_PERMANENT_RESIDENT
            or prior_status in CITIZEN_STATUSES
            or prior_status is ImmigrationStatus.LAWFUL_PERMANENT_RESIDENT
        ):
            raise StatusError("prior status applies only to permanent residents who adjusted")
        if document_type is None and (document_number or document_expires_on):
            raise StatusError("document details need a document type")
        if save_case_number is not None and not SAVE_CASE_RE.match(save_case_number):
            raise StatusError("SAVE case number must be 13 digits and 2 letters")
        if qualifying_quarters is not None and not 0 <= qualifying_quarters <= 200:
            raise StatusError("qualifying quarters must be between 0 and 200")
        if entry_date and status_granted_on and status_granted_on < entry_date and not citizen:
            # Status can be granted at entry (refugees) or later (asylees), never before.
            raise StatusError("status cannot be granted before entry")
        if sponsor_person_id is not None:
            if sponsor_person_id == person_id:
                raise StatusError("a person cannot sponsor themselves")
            self._person_exists(sponsor_person_id, "sponsor")
        canonical = (
            _canonical_number(document_number, "document number") if document_number else None
        )
        lineage_id = uuid.uuid4()  # ciphertext is bound to the lineage, stable across changes
        row = self.immigration.record(
            provenance,
            valid_from,
            valid_to,
            lineage_id=lineage_id,
            person_id=person_id,
            status=status,
            status_granted_on=status_granted_on,
            entry_date=entry_date,
            prior_status=prior_status,
            document_type=document_type,
            document_number_ciphertext=(
                self.cipher.encrypt(canonical, document_context(lineage_id)) if canonical else None
            ),
            document_expires_on=document_expires_on,
            save_case_number=save_case_number,
            military_connection=military_connection,
            qualifying_quarters=qualifying_quarters,
            sponsor_person_id=sponsor_person_id,
            **_attrs(self.registry, attributes),
        )
        log.info("immigration_status_recorded", fact_id=str(row.fact_id), status=status.value)
        return row

    def immigration_status(
        self, person_id: uuid.UUID, on: date, known_at: datetime | None = None
    ) -> ImmigrationStatusFact | None:
        rows = self.immigration.as_of(on, known_at, person_id=person_id)
        return rows[0] if rows else None

    def reveal_document_number(self, row: ImmigrationStatusFact) -> str | None:
        """Decrypt an immigration document number: the only path to plaintext, audited."""
        if row.document_number_ciphertext is None:
            return None
        audit_rows(self.session, AuditAction.REVEAL, [row], fields=["document_number"])
        return self.cipher.decrypt(row.document_number_ciphertext, document_context(row.lineage_id))

    # -- disability ---------------------------------------------------------------------

    def record_disability(
        self,
        person_id: uuid.UUID,
        disability_type: DisabilityType,
        determined_by: DisabilitySource,
        provenance: Provenance,
        valid_from: date,
        valid_to: date | None = None,
        *,
        onset_date: date | None = None,
        determined_on: date | None = None,
        next_review_on: date | None = None,
        va_rating_percent: int | None = None,
        attributes: tuple[str, Mapping[str, Any]] | None = None,
    ) -> DisabilityFact:
        if determined_by is DisabilitySource.SELF_REPORTED and determined_on is not None:
            raise StatusError("a self-reported disability has no determination date")
        if onset_date and determined_on and onset_date > determined_on:
            raise StatusError("onset cannot be after the determination")
        if determined_on and next_review_on and next_review_on <= determined_on:
            raise StatusError("the review must come after the determination")
        if va_rating_percent is not None and (
            determined_by is not DisabilitySource.VETERANS_AFFAIRS
            or not 0 <= va_rating_percent <= 100
            or va_rating_percent % 10
        ):
            raise StatusError("a VA rating is a multiple of 10 from 0 to 100, set by the VA")
        return self.disability.record(
            provenance,
            valid_from,
            valid_to,
            person_id=person_id,
            disability_type=disability_type,
            determined_by=determined_by,
            onset_date=onset_date,
            determined_on=determined_on,
            next_review_on=next_review_on,
            va_rating_percent=va_rating_percent,
            **_attrs(self.registry, attributes),
        )

    def disabilities_of(
        self, person_id: uuid.UUID, on: date, known_at: datetime | None = None
    ) -> list[DisabilityFact]:
        return self.disability.as_of(on, known_at, person_id=person_id)

    # -- Medicare -----------------------------------------------------------------------

    def record_medicare(
        self,
        person_id: uuid.UUID,
        part: MedicarePart,
        provenance: Provenance,
        valid_from: date,
        valid_to: date | None = None,
        *,
        premium_free: bool | None = None,
        plan_id: str | None = None,
        state_buy_in: bool = False,
        attributes: tuple[str, Mapping[str, Any]] | None = None,
    ) -> MedicareEntitlement:
        if (part is MedicarePart.A) != (premium_free is not None):
            raise StatusError("premium-free applies to Part A, and Part A needs it")
        if plan_id is not None:
            if part not in (MedicarePart.C, MedicarePart.D):
                raise StatusError("only Parts C and D have a plan")
            if not PLAN_ID_RE.match(plan_id):
                raise StatusError("plan id must look like S1234-001")
        if state_buy_in and part not in (MedicarePart.A, MedicarePart.B):
            raise StatusError("state buy-in covers Part A or B premiums only")
        return self.medicare.record(
            provenance,
            valid_from,
            valid_to,
            person_id=person_id,
            part=part,
            premium_free=premium_free,
            plan_id=plan_id,
            state_buy_in=state_buy_in,
            **_attrs(self.registry, attributes),
        )

    def medicare_parts(
        self, person_id: uuid.UUID, on: date, known_at: datetime | None = None
    ) -> dict[MedicarePart, MedicareEntitlement]:
        return {row.part: row for row in self.medicare.as_of(on, known_at, person_id=person_id)}

    # -- other coverage -----------------------------------------------------------------

    def record_other_coverage(
        self,
        person_id: uuid.UUID,
        coverage_type: CoverageType,
        carrier_name: str,
        provenance: Provenance,
        valid_from: date,
        valid_to: date | None = None,
        *,
        policy_holder_person_id: uuid.UUID | None = None,
        employer_name: str | None = None,
        policy_number: str | None = None,
        employee_premium: Decimal | None = None,
        premium_frequency: Frequency | None = None,
        attributes: tuple[str, Mapping[str, Any]] | None = None,
    ) -> OtherCoverage:
        carrier = carrier_name.strip()
        if not carrier:
            raise StatusError("carrier name is required")
        if employer_name is not None and coverage_type not in EMPLOYMENT_COVERAGE_TYPES:
            raise StatusError("only job-based coverage names an employer")
        if (employee_premium is None) != (premium_frequency is None):
            raise StatusError("a premium needs a frequency, and a frequency a premium")
        if employee_premium is not None and employee_premium < 0:
            raise StatusError("premium cannot be negative")
        if premium_frequency is Frequency.HOURLY:
            raise StatusError("premiums cannot be hourly")
        if policy_holder_person_id is not None and policy_holder_person_id != person_id:
            self._person_exists(policy_holder_person_id, "policy holder")
        canonical = _canonical_number(policy_number, "policy number") if policy_number else None
        lineage_id = uuid.uuid4()  # ciphertext is bound to the lineage, stable across changes
        return self.coverage.record(
            provenance,
            valid_from,
            valid_to,
            lineage_id=lineage_id,
            person_id=person_id,
            coverage_type=coverage_type,
            carrier_name=carrier,
            policy_holder_person_id=policy_holder_person_id,
            employer_name=employer_name,
            policy_number_ciphertext=(
                self.cipher.encrypt(canonical, policy_context(lineage_id)) if canonical else None
            ),
            policy_last4=canonical[-4:] if canonical else None,
            employee_premium=employee_premium,
            premium_frequency=premium_frequency,
            **_attrs(self.registry, attributes),
        )

    def coverage_of(
        self, person_id: uuid.UUID, on: date, known_at: datetime | None = None
    ) -> list[OtherCoverage]:
        return self.coverage.as_of(on, known_at, person_id=person_id)

    def reveal_policy_number(self, row: OtherCoverage) -> str | None:
        """Decrypt a policy number: the only path to plaintext, audited."""
        if row.policy_number_ciphertext is None:
            return None
        audit_rows(self.session, AuditAction.REVEAL, [row], fields=["policy_number"])
        return self.cipher.decrypt(row.policy_number_ciphertext, policy_context(row.lineage_id))

    # -- institutional stays ------------------------------------------------------------

    def admit(
        self,
        person_id: uuid.UUID,
        facility_type: FacilityType,
        facility_name: str,
        provenance: Provenance,
        admitted_on: date,
        *,
        facility_npi: str | None = None,
        pending_disposition: bool | None = None,
        expected_discharge_on: date | None = None,
        attributes: tuple[str, Mapping[str, Any]] | None = None,
    ) -> InstitutionalStay:
        name = facility_name.strip()
        if not name:
            raise StatusError("facility name is required")
        if facility_npi is not None and not NPI_RE.match(facility_npi):
            raise StatusError("NPI must be 10 digits")
        if (facility_type is FacilityType.CORRECTIONAL) != (pending_disposition is not None):
            raise StatusError("pending disposition is recorded for correctional stays only")
        if expected_discharge_on is not None and expected_discharge_on <= admitted_on:
            raise StatusError("expected discharge must be after admission")
        row = self.stays.record(
            provenance,
            admitted_on,
            person_id=person_id,
            facility_type=facility_type,
            facility_name=name,
            facility_npi=facility_npi,
            pending_disposition=pending_disposition,
            expected_discharge_on=expected_discharge_on,
            **_attrs(self.registry, attributes),
        )
        log.info("admitted", fact_id=str(row.fact_id), facility_type=facility_type.value)
        return row

    def discharge(
        self, stay: InstitutionalStay, discharged_on: date, provenance: Provenance
    ) -> InstitutionalStay:
        admitted = cast(date, stay.valid_period.lower)  # admit() always sets it
        if discharged_on <= admitted:
            raise StatusError("discharge must be after admission")
        # After admission, so ``end`` shortens the stay rather than retracting it.
        return cast(InstitutionalStay, self.stays.end(stay.lineage_id, discharged_on, provenance))

    def stay_on(
        self, person_id: uuid.UUID, on: date, known_at: datetime | None = None
    ) -> InstitutionalStay | None:
        rows = self.stays.as_of(on, known_at, person_id=person_id)
        return rows[0] if rows else None
