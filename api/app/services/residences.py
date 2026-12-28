"""Where a person lives or gets mail, recorded by a worker (#50):
docs/architecture/tmsis.md#what-a-worker-records. A move ends the residence of the same kind on
the day it begins, as HouseholdGraph keeps one of each kind at a time."""

import uuid
from datetime import date

from sqlalchemy.orm import Session

from app.models.household import LivingArrangement, Residence, ResidenceType
from app.services.evidence import Provenance
from app.services.household import AddressIn, HouseholdGraph
from app.services.person import PersonService


class Residences:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.graph = HouseholdGraph(session)
        self.people = PersonService(session)

    def record(
        self,
        person_id: uuid.UUID,
        kind: ResidenceType,
        arrangement: LivingArrangement,
        address: AddressIn | None,
        valid_from: date,
        said: Provenance,
    ) -> Residence:
        """The person's ``kind`` of residence from ``valid_from``, ending the one before it.
        ``GraphError`` for an address that can't be (or a home with none, unless homeless);
        ``GraphConflictError`` if one of this kind is already recorded from a later day."""
        self.people.get(person_id)
        place = self.graph.address(address) if address is not None else None
        for held in self.graph.residences.as_of(
            valid_from, person_id=person_id, residence_type=kind
        ):
            self.graph.residences.end(held.lineage_id, valid_from, said)
        return self.graph.set_residence(
            person_id, place.id if place else None, kind, arrangement, said, valid_from
        )

    def listed(self, person_id: uuid.UUID) -> list[Residence]:
        """Every residence as now believed, the earliest first, on this record and every one
        merged into it."""
        self.people.get(person_id)
        rows = [
            r
            for record in self.people.records_of(person_id)
            for r in self.graph.residences.during(date.min, date.max, person_id=record)
        ]
        return sorted(rows, key=lambda r: (r.valid_period.lower or date.min, str(r.id)))
