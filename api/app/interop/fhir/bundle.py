"""One person's Medicaid record as a FHIR R4 bundle, and their access history as another (#49).

Read-only: everything true on one day, as on record now. Only someone with Medicaid or a Medicare
Savings Program that day has one, and it holds what administering that coverage needs (42 CFR
431.302): SNAP coverage and representatives are left out, and so is a relative who isn't on the
Medicaid application, since only the SNAP household names them (7 CFR 272.1(c)). What can't be
said correctly is left out and counted by a reason, never guessed at.

Only test bundles: this refuses production and any real Social Security number, as every exchange
file does. No Social Security number is ever in a bundle.
"""

import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.core.config import get_settings
from app.db.base import Base
from app.db.temporal import EvidenceBase
from app.interop.fhir import resources as fhir
from app.interop.fhir.definitions import problems
from app.models.application import ApplicationPerson
from app.models.determinations import Determination, EligibilitySegment
from app.models.facts import PersonFact
from app.models.household import Address, Relationship, RelationshipType, Residence
from app.models.person import (
    IdentifierType,
    NameUse,
    PersonIdentifier,
)
from app.models.status import MedicareEntitlement, OtherCoverage
from app.models.x12 import ManagedCarePlan
from app.notices.snap import RHODE_ISLAND
from app.rules import Program
from app.services.audit import default_audit_log
from app.services.deaths import CODE as DEATH
from app.services.evidence import EvidenceRepository
from app.services.facts import current_attributes
from app.services.household import HouseholdGraph
from app.services.identifiers import is_synthetic_ssn
from app.services.medicaid_renewals import RenewalReader
from app.services.msis_numbers import msis_number
from app.services.person import PersonService
from app.services.representatives import Representatives

PROGRAMS = (Program.MSP, Program.NON_MAGI_MEDICAID, Program.MAGI_MEDICAID)
# Ids of resources no single row stands for are made from the row they come from, always the same.
NAMESPACE = uuid.UUID("0b8b7b5e-6f0f-4f0e-9a39-6d2a3f1c4e49")

REASONS = {
    "federal_tax_information": "coverage decided on federal tax information, not redisclosed",
    "not_on_the_application": "a relative who isn't on the Medicaid application",
    "no_relationship_code": "someone who is neither family nor has charge of the person",
    "no_name": "a relative with no legal name on record",
    "snap_representative": "a representative for SNAP only",
}


class FhirRefusedError(Exception):
    """No bundle is written. Says which rule, never a value."""


@dataclass
class FhirRun:
    """What was written. The counts are about nobody; ``bundle`` is about one person."""

    bundle: dict[str, Any]
    resources: Counter[str] = field(default_factory=Counter)
    left_out: Counter[str] = field(default_factory=Counter)


class PersonBundle:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.people = PersonService(session)
        self.graph = HouseholdGraph(session)
        self.resources: list[fhir.Resource] = []
        self.sources: list[fhir.Resource] = []
        self.disclosed: list[Base] = []
        self.left_out: Counter[str] = Counter()

    def write(self, person_id: uuid.UUID, on: date, made: datetime) -> FhirRun:
        """The person's record on ``on``, made at ``made``. ``FhirRefusedError`` when it can't be
        written; ``PersonNotFoundError`` for nobody on record."""
        _test_only()
        if on > made.astimezone(RHODE_ISLAND).date():
            raise FhirRefusedError("the day is still to come")
        me = self.people.resolve(person_id).id
        records = self.people.records_of(me)
        self._only_synthetic(records)
        segments = self._segments(records, on)
        if not segments:
            raise FhirRefusedError("no Medicaid or Medicare Savings Program to report that day")
        number = msis_number(self.session, me)
        self.disclosed.append(number)

        self._patient(me, records, number.number, on)
        applied_with = self._applications(me, [s for s, _ in segments])
        self._related(me, records, applied_with, on)
        for segment, goes_on in segments:
            self._add(fhir.medicaid(segment, me, number.number, goes_on), segment)
            source = uuid.uuid5(NAMESPACE, f"provenance:{segment.id}")
            self.sources.append(fhir.decision_source(source, segment))
        self._other_coverage(me, records, on)
        self._representatives(me, on)

        bundle = _bundle([*self.resources, *self.sources], made)
        # Each row once, though an address, say, may be in several resources.
        once = {(type(r).__name__, r.id): r for r in self.disclosed}  # type: ignore[attr-defined]
        default_audit_log().record_disclosure(self.session, list(once.values()))
        return FhirRun(bundle, _kinds(bundle), self.left_out)

    def _add(self, resource: fhir.Resource, *rows: Base) -> None:
        """A resource and the rows it was made from, each with where it came from."""
        self.resources.append(resource)
        self.disclosed += rows
        about = (resource["resourceType"], uuid.UUID(resource["id"]))
        self.sources += [
            fhir.evidence_source(row, about) for row in rows if isinstance(row, EvidenceBase)
        ]

    # -- who may be in one -----------------------------------------------------------------

    def _only_synthetic(self, records: set[uuid.UUID]) -> None:
        for row in self.people.identifiers.as_of(
            date.max,
            where=(PersonIdentifier.person_id.in_(records),),
            id_type=IdentifierType.SSN,
        ):
            if not is_synthetic_ssn(self.people.reveal_identifier(row)):
                raise FhirRefusedError("only people with synthetic Social Security numbers")

    def _segments(self, records: set[uuid.UUID], on: date) -> list[tuple[EligibilitySegment, bool]]:
        """Coverage that day, and whether it only goes on until its renewal is decided."""
        rows = self.session.scalars(
            select(EligibilitySegment)
            .where(
                EligibilitySegment.person_id.in_(records),
                EligibilitySegment.program.in_(PROGRAMS),
                func.upper_inf(EligibilitySegment.recorded_period),
                func.lower(EligibilitySegment.period) <= on,
            )
            .order_by(func.lower(EligibilitySegment.period), EligibilitySegment.id)
        )
        renewals = RenewalReader(self.session)
        found = []
        for row in rows:
            goes_on = renewals.goes_on(row, on)
            if not goes_on and row.period.upper is not None and row.period.upper <= on:
                continue
            if self.session.get_one(Determination, row.determination_id).fti:
                self.left_out["federal_tax_information"] += 1
                continue
            found.append((row, goes_on))
        return found

    # -- the person ------------------------------------------------------------------------

    def _patient(self, me: uuid.UUID, records: set[uuid.UUID], medicaid_id: str, on: date) -> None:
        # The latest on record, whatever the day: a name or birth date is dated from the day it was
        # first reported, which can be after a month that is covered retroactively.
        names = [
            row
            for use in fhir.NAME_USE
            for row in self.people.names.as_of(date.max, person_id=me, name_use=use)
        ]
        born = self.people.demographics.as_of(date.max, person_id=me)
        if not born or not any(n.name_use is NameUse.LEGAL for n in names):
            raise FhirRefusedError("no legal name or birth date on record")
        homes = []
        for home in self.graph.residences.as_of(on, where=(Residence.person_id.in_(records),)):
            at = self.session.get(Address, home.address_id) if home.address_id else None
            if at is not None:  # someone homeless may have none to give
                homes.append((home, at))
        phones = self._facts(records, "phone", on)
        deaths = self._facts(records, DEATH, on)
        self._add(
            fhir.patient(
                me,
                medicaid_id,
                names,
                born[0],
                homes,
                [current_attributes(p) for p in phones],
                min((d.valid_period.lower for d in deaths if d.valid_period.lower), default=None),
            ),
            *names,
            born[0],
            *(row for pair in homes for row in pair),
            *phones,
            *deaths,
        )

    def _facts(self, records: set[uuid.UUID], code: str, on: date) -> list[PersonFact]:
        return EvidenceRepository(self.session, PersonFact).as_of(
            on, where=(PersonFact.person_id.in_(records),), fact_type_code=code
        )

    # -- the people around them ------------------------------------------------------------

    def _applications(self, me: uuid.UUID, segments: list[EligibilitySegment]) -> set[uuid.UUID]:
        """Each application that coverage came from, as a group; everyone on one of them."""
        decided = {s.determination_id for s in segments}
        ids = self.session.scalars(
            select(Determination.application_id)
            .where(Determination.id.in_(decided), Determination.application_id.is_not(None))
            .distinct()
        )
        everyone: set[uuid.UUID] = set()
        for application_id in sorted(i for i in ids if i is not None):
            rows = list(
                self.session.scalars(
                    select(ApplicationPerson)
                    .where(ApplicationPerson.application_id == application_id)
                    .order_by(ApplicationPerson.position)
                )
            )
            listed = list(dict.fromkeys(self.people.resolve(row.person_id).id for row in rows))
            everyone |= set(listed)
            self._add(fhir.group(application_id, listed, me), *rows)
        return everyone

    def _related(
        self, me: uuid.UUID, records: set[uuid.UUID], applied_with: set[uuid.UUID], on: date
    ) -> None:
        seen = set()
        for record in sorted(records):
            for found in self.graph.relationships_of(record, on):
                other = self.people.resolve(found.person_id).id
                # Said again on a record that was merged into this one.
                if other == me or (other, found.rel_type) in seen:
                    continue
                seen.add((other, found.rel_type))
                if other not in applied_with:
                    self.left_out["not_on_the_application"] += 1
                elif found.rel_type not in fhir.RELATIONSHIP:
                    self.left_out["no_relationship_code"] += 1
                else:
                    self._relative(me, other, found.rel_type, found.fact)

    def _relative(
        self, me: uuid.UUID, other: uuid.UUID, kind: RelationshipType, row: Relationship
    ) -> None:
        names = self.people.names.as_of(date.max, person_id=other, name_use=NameUse.LEGAL)
        if not names:
            self.left_out["no_name"] += 1
            return
        # Its own id: the same record, read from the other side, is another resource.
        resource_id = uuid.uuid5(NAMESPACE, f"{row.fact_id}:{me}")
        self._add(
            fhir.related_person(resource_id, me, kind, names[0], row.valid_period), row, names[0]
        )

    # -- coverage from others --------------------------------------------------------------

    def _other_coverage(self, me: uuid.UUID, records: set[uuid.UUID], on: date) -> None:
        for row in self._facts(records, "managed_care_enrollment", on):
            said = current_attributes(row)
            plan = self.session.scalar(
                select(ManagedCarePlan.name).where(ManagedCarePlan.plan_id == said["plan_id"])
            )
            self._add(fhir.managed_care(row.fact_id, me, said, plan, row.valid_period), row)
        parts = EvidenceRepository(self.session, MedicareEntitlement).as_of(
            on, where=(MedicareEntitlement.person_id.in_(records),)
        )
        number = self._medicare_number(records) if parts else None
        for part in parts:
            self._add(fhir.medicare(part, me, number), part)
        for held in EvidenceRepository(self.session, OtherCoverage).as_of(
            on, where=(OtherCoverage.person_id.in_(records),)
        ):
            self._add(fhir.other_coverage(held, me, held.policy_holder_person_id in records), held)

    def _medicare_number(self, records: set[uuid.UUID]) -> str | None:
        rows = self.people.identifiers.as_of(
            date.max,
            where=(PersonIdentifier.person_id.in_(records),),
            id_type=IdentifierType.MEDICARE_MBI,
        )
        return self.people.reveal_identifier(rows[0]) if rows else None

    # -- representatives -------------------------------------------------------------------

    def _representatives(self, me: uuid.UUID, on: date) -> None:
        for found in Representatives(self.session).in_force({me}, on):
            row, value = found.row, found.value
            if value.program != "medicaid":
                self.left_out["snap_representative"] += 1
                continue
            self._add(fhir.representative(row.lineage_id, me, value, row.valid_period), row)
            self.resources.append(
                fhir.consent(row.fact_id, me, row.lineage_id, value, row.valid_period)
            )


def access_history(session: Session, person_id: uuid.UUID, made: datetime) -> FhirRun:
    """Who used the person's records and why, as FHIR audit events, newest first. Reading it is
    recorded too, as the audit page's is (``app/routes/audit.py``)."""
    _test_only()
    me = PersonService(session).resolve(person_id).id
    log = default_audit_log()
    bundle = _bundle([fhir.audit_event(row, me) for row in log.access_history(me)], made)
    log.record(AuditAction.READ, "audit_event", [], subject_person_ids=[me])
    return FhirRun(bundle, _kinds(bundle))


def _test_only() -> None:
    if get_settings().is_production:
        raise FhirRefusedError("only a test bundle is written, never in production")


def _bundle(resources: list[fhir.Resource], made: datetime) -> dict[str, Any]:
    bundle = fhir.given(
        resourceType="Bundle",
        # HL7's own mark for test data.
        meta={"security": [fhir.coded(fhir.REASON, "HTEST")]},
        type="collection",
        timestamp=fhir.instant(made),
        entry=[{"fullUrl": f"urn:uuid:{r['id']}", "resource": r} for r in resources],
    )
    if wrong := problems(bundle):
        # Where, never what: a path in the bundle names nobody.
        raise FhirRefusedError("not valid FHIR R4: " + "; ".join(wrong))
    return bundle


def _kinds(bundle: dict[str, Any]) -> Counter[str]:
    return Counter(entry["resource"]["resourceType"] for entry in bundle.get("entry", []))
