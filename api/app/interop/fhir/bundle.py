"""One person's Medicaid record as a FHIR R4 bundle, and their access history as another (#49).

What may be in the record, and who may have one, is ``app/interop/record.py``.
"""

import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.db.base import Base
from app.db.temporal import EvidenceBase
from app.interop.fhir import resources as fhir
from app.interop.fhir.definitions import problems
from app.interop.record import (
    ExchangeRefusedError,
    MedicaidRecord,
    RecordReader,
    Relative,
    refuse_production,
)
from app.services.audit import default_audit_log
from app.services.facts import current_attributes
from app.services.person import PersonService

# Ids of resources no single row stands for are made from the row they come from, always the same.
NAMESPACE = uuid.UUID("0b8b7b5e-6f0f-4f0e-9a39-6d2a3f1c4e49")


@dataclass
class FhirRun:
    """What was written. The counts are about nobody; ``bundle`` is about one person."""

    bundle: dict[str, Any]
    resources: Counter[str] = field(default_factory=Counter)
    left_out: Counter[str] = field(default_factory=Counter)


class PersonBundle:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.reader = RecordReader(session)
        self.resources: list[fhir.Resource] = []
        self.sources: list[fhir.Resource] = []

    def write(self, person_id: uuid.UUID, on: date, made: datetime) -> FhirRun:
        """The person's record on ``on``, made at ``made``. ``ExchangeRefusedError`` when it can't
        be written; ``PersonNotFoundError`` for nobody on record."""
        record = self.reader.read(person_id, on, made)
        me = record.person_id
        self._patient(record)
        for application_id, listed in record.applications:
            self._add(fhir.group(application_id, listed, me))
        for relative in record.relatives:
            self._relative(me, relative)
        for segment, goes_on in record.segments:
            self._add(fhir.medicaid(segment, me, record.medicaid_id, goes_on))
            source = uuid.uuid5(NAMESPACE, f"provenance:{segment.id}")
            self.sources.append(fhir.decision_source(source, segment))
        self._other_coverage(record)
        for row, value in record.representatives:
            self._add(fhir.representative(row.lineage_id, me, value, row.valid_period), row)
            self.resources.append(
                fhir.consent(row.fact_id, me, row.lineage_id, value, row.valid_period)
            )
        bundle = _bundle([*self.resources, *self.sources], made)
        record.disclose(self.session)
        return FhirRun(bundle, _kinds(bundle), record.left_out)

    def _add(self, resource: fhir.Resource, *rows: Base) -> None:
        """A resource and the records it was made from, each with where it came from."""
        self.resources.append(resource)
        about = (resource["resourceType"], uuid.UUID(resource["id"]))
        self.sources += [
            fhir.evidence_source(row, about) for row in rows if isinstance(row, EvidenceBase)
        ]

    def _patient(self, record: MedicaidRecord) -> None:
        self._add(
            fhir.patient(
                record.person_id,
                record.medicaid_id,
                record.names,
                record.born,
                record.homes,
                [current_attributes(p) for p in record.phones],
                record.died,
                current_attributes(record.race_ethnicity) if record.race_ethnicity else {},
            ),
            *record.names,
            record.born,
            *(row for pair in record.homes for row in pair),
            *record.phones,
            *record.deaths,
            *([record.race_ethnicity] if record.race_ethnicity else []),
        )

    def _relative(self, me: uuid.UUID, other: Relative) -> None:
        # Its own id: the same record, read from the other side, is another resource.
        resource_id = uuid.uuid5(NAMESPACE, f"{other.row.fact_id}:{me}")
        self._add(
            fhir.related_person(resource_id, me, other.kind, other.name, other.row.valid_period),
            other.row,
            other.name,
        )

    def _other_coverage(self, record: MedicaidRecord) -> None:
        me = record.person_id
        for row, plan in record.managed_care:
            said = current_attributes(row)
            self._add(fhir.managed_care(row.fact_id, me, said, plan, row.valid_period), row)
        for part in record.medicare:
            self._add(fhir.medicare(part, me, record.medicare_number), part)
        for held, holds_it in record.other_coverage:
            self._add(fhir.other_coverage(held, me, holds_it), held)


def access_history(session: Session, person_id: uuid.UUID, made: datetime) -> FhirRun:
    """Who used the person's records and why, as FHIR audit events, newest first. Reading it is
    recorded too, as the audit page's is (``app/routes/audit.py``)."""
    refuse_production()
    me = PersonService(session).resolve(person_id).id
    log = default_audit_log()
    bundle = _bundle([fhir.audit_event(row, me) for row in log.access_history(me)], made)
    log.record(AuditAction.READ, "audit_event", [], subject_person_ids=[me])
    return FhirRun(bundle, _kinds(bundle))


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
        raise ExchangeRefusedError("not valid FHIR R4: " + "; ".join(wrong))
    return bundle


def _kinds(bundle: dict[str, Any]) -> Counter[str]:
    return Counter(entry["resource"]["resourceType"] for entry in bundle.get("entry", []))
