"""Authorized representatives (#42): docs/architecture/authorized-representatives.md.

A designation is a fact about the person represented (for SNAP, the household's applicant): the
fact type ``authorized_representative``. The representative is never a person on record and never
in a program household. What the law rules out is refused here, before anything is recorded.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource
from app.facts import REGISTRY
from app.facts.types import AuthorizedRepresentativeV1, Refusal
from app.models.facts import PersonFact
from app.services.evidence import EvidenceRepository, Provenance
from app.services.facts import PersonFactService, current_attributes
from app.services.person import PersonService

CODE = "authorized_representative"


class RepresentativeNotFoundError(Exception):
    """No designation with this lineage is about this person."""


class RepresentativeRefusedError(Exception):
    def __init__(self, problems: list[Refusal]) -> None:
        super().__init__("refused")
        self.problems = problems


@dataclass(frozen=True)
class Designation:
    row: PersonFact
    value: AuthorizedRepresentativeV1


class Representatives:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.facts = PersonFactService(session)
        self.people = PersonService(session)

    def record(
        self,
        person_id: uuid.UUID,
        attributes: dict[str, Any],
        source: EvidenceSource,
        disqualified: bool,
        today: date,
    ) -> PersonFact:
        """Record a designation, in force from the day it was signed. Refused, with every reason,
        when the law doesn't allow it."""
        self.people.get(person_id)
        _, clean = REGISTRY.validate(CODE, attributes)
        value = AuthorizedRepresentativeV1.model_validate(clean)
        if problems := value.refusals(disqualified, today):
            raise RepresentativeRefusedError(problems)
        said = Provenance(source=source, reported_on=today)
        return self.facts.record(person_id, CODE, clean, said, valid_from=value.signed_on)

    def listed(self, person_id: uuid.UUID) -> list[Designation]:
        """Every designation as now believed, in force or ended, the earliest first; on this
        person's record and every one merged into it."""
        self.people.get(person_id)
        rows = self.session.scalars(
            select(PersonFact)
            .where(PersonFact.person_id.in_(self.people.records_of(person_id)))
            .where(PersonFact.fact_type_code == CODE)
            .where(func.upper_inf(PersonFact.recorded_period))
            .where(~func.isempty(PersonFact.valid_period))
            .order_by(func.lower(PersonFact.valid_period), PersonFact.id)
        )
        return [_designation(row) for row in rows]

    def in_force(
        self, person_ids: set[uuid.UUID], on: date, known_at: datetime | None = None
    ) -> list[Designation]:
        """Designations of these people in force on ``on``, as believed at ``known_at`` (now by
        default)."""
        found = []
        for person_id in sorted(person_ids):
            for record in sorted(self.people.records_of(person_id)):
                found += [
                    _designation(t.fact) for t in self.facts.as_of(record, CODE, on, known_at)
                ]
        return found

    def end(self, person_id: uuid.UUID, lineage_id: uuid.UUID, on: date, today: date) -> None:
        """It no longer holds from ``on``: withdrawn by the person, given up by the
        representative, or the legal authority changed (435.923(c)). Ended on its first day, it
        was never in force."""
        mine = {d.row.lineage_id for d in self.listed(person_id) if _open_on(d.row, on)}
        if lineage_id not in mine:
            raise RepresentativeNotFoundError(str(lineage_id))
        said = Provenance(source=EvidenceSource.CASEWORKER, reported_on=today)
        EvidenceRepository(self.session, PersonFact).end(lineage_id, on, said)


def _designation(row: PersonFact) -> Designation:
    return Designation(row, AuthorizedRepresentativeV1.model_validate(current_attributes(row)))


def _open_on(row: PersonFact, on: date) -> bool:
    period = row.valid_period
    lower, upper = period.lower, period.upper
    return (lower is None or lower <= on) and (upper is None or on < upper)
