"""A person's death (#52): docs/architecture/death.md.

A death is the fact type ``death``, valid from the day of death and never ending. A worker records
it from what the State learned (SSA's data, a death certificate, the facility, family). A report
of death can be wrong, so one recorded in error is retracted, never written over: what was
believed stays in history. A person has one death on record at a time, across their merged
records.
"""

import uuid
from collections.abc import Iterable
from datetime import date, datetime
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.facts import PersonFact
from app.models.person import PersonDemographic
from app.rules.programs.medicaid.death import DeathFacts
from app.services.evidence import EvidenceRepository, Provenance
from app.services.facts import PersonFactService
from app.services.person import PersonService

CODE = "death"
# What confirms a death (42 CFR 431.213(a): "factual information confirming the death"): a death
# certificate or other document, or SSA's data. A report from a facility or family, or a worker's
# own finding without either, is recorded but confirms nothing, and ends no coverage.
CONFIRMING = frozenset({EvidenceSource.DOCUMENT, EvidenceSource.SSA_SVES})
Refusal = Literal["future_date", "before_birth", "already_recorded"]


class DeathRefusedError(Exception):
    def __init__(self, reason: Refusal) -> None:
        super().__init__(reason)
        self.reason = reason


class DeathNotFoundError(Exception):
    """No death is on record for this person."""


class Deaths:
    def __init__(self, session: Session, people: PersonService | None = None) -> None:
        self.session = session
        self.people = people or PersonService(session)
        self.person_facts = PersonFactService(session)

    def record(
        self,
        person_id: uuid.UUID,
        died_on: date,
        reported_by: str,
        source: EvidenceSource,
        today: date,
    ) -> PersonFact:
        """Record that the person died on ``died_on``. Refused for a day after ``today``, before
        the date of birth on record today, or when a death is already on record (retract it
        first)."""
        self.people.get(person_id)
        if died_on > today:
            raise DeathRefusedError("future_date")
        records = self.people.records_of(self.people.resolve(person_id).id)
        births = self.people.demographics.as_of(
            today, where=(PersonDemographic.person_id.in_(records),)
        )
        if any(died_on < b.date_of_birth for b in births):
            raise DeathRefusedError("before_birth")
        if self._current(records):
            raise DeathRefusedError("already_recorded")
        said = Provenance(
            source=source,
            verification_status=VerificationStatus.VERIFIED
            if source in CONFIRMING
            else VerificationStatus.UNVERIFIED,
            reported_on=today,
        )
        return self.person_facts.record(
            person_id, CODE, {"reported_by": reported_by}, said, died_on
        )

    def retract(self, person_id: uuid.UUID, source: EvidenceSource, today: date) -> None:
        """The death on record was reported in error: the person is alive. ``source`` is what
        shows it, kept with the retraction."""
        self.people.get(person_id)
        rows = self._current(self.people.records_of(self.people.resolve(person_id).id))
        if not rows:
            raise DeathNotFoundError
        repository = EvidenceRepository(self.session, PersonFact)
        for row in rows:
            repository.retract(row.fact_id, Provenance(source=source, reported_on=today))

    def on_record(self, person_id: uuid.UUID) -> PersonFact | None:
        """The death on record now, on the person's record or one merged into it, if any."""
        rows = self._current(self.people.records_of(person_id))
        return rows[0] if rows else None

    def facts(self, people: Iterable[uuid.UUID], known_at: datetime) -> dict[str, DeathFacts]:
        """Each person's death on record at ``known_at``, on their record or one merged into it,
        keyed by person id as the Medicaid rules name people: the input of ``medicaid.alive``."""
        found: dict[str, DeathFacts] = {}
        for person in people:
            records = self.people.records_of(person)
            rows = EvidenceRepository(self.session, PersonFact).as_of(
                date.max,
                known_at,
                where=(PersonFact.person_id.in_(list(records)),),
                fact_type_code=CODE,
            )
            for row in rows:
                lower = row.valid_period.lower
                if lower is not None:
                    found[str(person)] = DeathFacts(
                        died_on=lower,
                        source=row.source,
                        verification=row.verification_status,
                        fact_id=row.fact_id,
                    )
        return found

    def _current(self, records: Iterable[uuid.UUID]) -> list[PersonFact]:
        return list(
            self.session.scalars(
                select(PersonFact).where(
                    PersonFact.person_id.in_(list(records)),
                    PersonFact.fact_type_code == CODE,
                    func.upper_inf(PersonFact.recorded_period),
                    ~func.isempty(PersonFact.valid_period),
                )
            )
        )
